#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
"""
import ctypes
import ctypes.wintypes as wt
import glob
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from urllib.parse import urlparse

try:
    import winreg
except ImportError:
    winreg = None

# ---- services re-export（拆分）----
from services._win import (
    ROOT,
    APP_DIR,
    RULES_FILE,
    DATA_ROOT,
    CFG_DIR,
    BACKUP,
    DATA,
    LOG_DIR,
    BK_REGISTRY,
    BK_PROFILE,
    BK_CONTEXT,
    BK_GPU,
    BK_OEM,
    BK_DRIVERS,
    OEM_LOGO_DIR,
    JOURNAL,
    DISK_HIST,
    HIVE,
    is_admin,
    _CHILD_SEM,
    run,
    _PS_PREFIX,
    ps,
    split_hive,
    _hive_keys,
    _HIVE_KEYS,
    reg_read,
    reg_write,
    _delete_tree,
    reg_delete,
    reg_can_write,
    svc_running,
    MEMORYSTATUSEX,
    FILETIME,
    _k32,
    _bad_handle,
    _HIVE_NAMES,
    _reg_delete_tree,
    _CREDENTIAL,
    _reg_key_exists,
    _SHFILEOPSTRUCTW,
    _SHQUERYRBINFO,
    _FO_DELETE,
    _FOF_SILENT,
    _FOF_NOCONFIRMATION,
    _FOF_ALLOWUNDO,
    _FOF_NOERRORUI,
    _REG_TYPE_SZ,
    _BACKUP_HEADER,
    _utf16z,
    _multi_sz_bytes,
    _hex_bytes,
    _reg_key_to_text,
    _reg_backup,
    _snap_value,
    _reg_values_snapshot,
    _reg_backup_both,
    _VER_DLL,
    _SHLWAPI,
    _SC_MANAGER_CONNECT,
    _SERVICE_QUERY_STATUS,
    _SERVICE_CHANGE_CONFIG,
    _SERVICE_NO_CHANGE,
    _SERVICE_STATUS_PROCESS,
    _advapi,
    _TH32CS_SNAPPROCESS,
    _PROC_QUERY_LIMITED,
    _PROCESSENTRY32W,
    _PROCESS_MEMORY_COUNTERS,
    get_process_handle_count,
    CCH_RM_SESSION_KEY,
    CCH_RM_MAX_APP_NAME,
    CCH_RM_MAX_SVC_NAME,
    ERROR_MORE_DATA,
    _RM_APP_RM_CRITICAL,
    RM_UNIQUE_PROCESS,
    RM_PROCESS_INFO,
    _rm,
    _RM_CRITICAL,
    _IOCTL_STORAGE_QUERY_PROPERTY,
    _INVALID_HANDLE,
    _STORAGE_PROTOCOL_SPECIFIC_DATA,
    _STORAGE_PROPERTY_QUERY_HDR,
    _IOCTL_ATA_PASS_THROUGH_DIRECT,
    _IOCTL_SCSI_PASS_THROUGH_DIRECT,
    _ATA_CMD_SMART,
    _ATA_SMART_READ_DATA,
    _ATA_SMART_LBA_MID,
    _ATA_SMART_LBA_HIGH,
    _ATA_FLAGS_DATA_IN,
    _ATA_FLAGS_DRDY_REQUIRED,
    _SCSI_IOCTL_DATA_IN,
    _ATA_SMART_TIMEOUT,
    _ATA_PASS_THROUGH_DIRECT,
    _SCSI_PASS_THROUGH_DIRECT,
    _ATA_ATTR_NAMES,
    _SCAN_TRUNC,
    _SCAN_TRUNC_MAX,
    _note_enum_trunc,
    _reg_values,
    _subkeys,
    _WINT_TYPES,
    _KNOWN_FOLDERS,
    _KNOWN_FOLDER_CACHE,
    _GUID,
    _guid_from_str,
    known_folder,
    _PROCESS_SET_INFORMATION,
    _PROCESS_QUERY_LIMITED_INFORMATION,
    _PROCESS_SET_QUOTA,
    _PROCESS_QUERY_INFORMATION,
    _THREAD_SET_INFORMATION,
    _THREAD_QUERY_INFORMATION,
    _TH32CS_SNAPTHREAD,
    PDH_FMT_COUNTERVALUE,
    _PDH_FMT_DOUBLE,
    _PDH_FMT_NOCAP100,
    _PDH_MORE_DATA,
    _pdh,
    _reg_backup_values,
    _reg_multi_read,
    _reg_multi_write,
    clear_memory_list,
    MEMORY_LIST_COMMANDS,
    _STATUS_PRIVILEGE_NOT_HELD,
    set_file_cache,
    query_timer_resolution,
    set_timer_resolution,
)

from services._pure import (
    hex_md5,
    _val_match,
    _merge_kv_string,
    _SYS_NAME_HINTS,
    _app_kind,
    _cn_date_to_yyyymmdd,
    _NUM8_RE,
    norm_date,
    _UNINST_VER_RE,
    _UNINST_JUNK_RE,
    _uninst_norm_name,
    _STOP_WORDS,
    _res_tokens,
    _res_score,
    _res_hit,
    _norm_name,
    _FT_EPOCH,
    _ft_from_unix,
    _unix_from_ft,
    _norm_path,
    _parse_iso_utc,
    _ver_tuple,
    _is_guid,
    cores_to_mask,
    _fmt_b,
    _parse_size_text,
    DISPLAY_CLASS_GUID,
    VENDOR_TEMPLATES,
    _nv_tmpl,
    _nv_label,
    leak_verdict,
)

from services.hw import (
    _SYS_BASIC_LOCK,
    mem_status,
    _cpu_prev,
    _CPU_MIN_WIN,
    cpu_percent,
    _SYS_BASIC,
    _WIN_RELEASE_BY_BUILD,
    os_release,
    cpu_base_mhz,
    sys_basic,
    disks,
    _UPTIME_CACHE,
    uptime_seconds,
    boot_time,
    _VENDOR_CN,
    _VENDOR_KEYS,
    vendor_cn,
    _BASEBOARD,
    baseboard,
    _EDID_VENDOR,
    _MONITORS,
    _edid_parse,
    _FAKE_MON_NAMES,
    _monitor_score,
    monitors,
    monitor_ghosts,
    _MEM_MODULES,
    _MEM_TYPES,
    memory_modules,
    _HW_EXTRA,
    hw_extra,
    _GPU_VRAM,
    gpu_vram,
    _GPU_CLASS,
)

from services.software import (
    UNINSTALL_ROOTS,
    _SOFTWARE_CACHE,
    _KB_RE,
    _uninst_exe_missing,
    list_software,
    _HOTFIX_CACHE,
    _HOTFIX_TTL,
    _HF_DESC,
    list_hotfix,
    STARTUP_LOCATIONS,
    parse_uninstall_cmd,
    _exe_from_path,
    _APPR_KEYS,
    _APPR_KIND,
    _PUB_CACHE,
    _approved_state,
    _ver_dll,
    file_publisher,
    _SVC_REG_CACHE,
    _SVC_REG_LOCK,
    services_registry,
    service_reverse_deps,
    _SVC_START_NAMES,
    resolve_indirect,
    service_detail,
    find_service_for,
    _SVC_STATE_TEXT,
    service_state,
    service_state_text,
    UWP_PROTECTED,
    _UWP_CACHE,
    _UWP_LOCK,
    _UWP_TTL,
    _uwp_protected,
    list_uwp_apps,
    service_status,
    list_startup,
    list_services,
    _svc_start_value,
    list_tasks,
)

from services.net import (
    _NET_ADAPTERS_FAIL_TTL,
    DNS_SERVERS,
    DNS_V6_SERVERS,
    _ICMP,
    _icmp_init,
    _icmp_ping_v4,
    ping_ms,
    _icmp_ping_series,
    _quality_stat,
    net_gateway,
    QUALITY_TARGETS,
    net_quality,
    _nq_path,
    net_quality_history,
    net_quality_sample,
    net_quality_summary,
    _proc_names,
    net_connections,
    net_port_owner,
    _dns_probe,
    _dns_parse_answer,
    local_dns_servers,
    dns_test,
    ping_host,
    ping_once,
    _net_split_ep,
    _net_ports_via_netstat,
    net_ports,
    _PdhQuery,
    pdh_instances,
    _perf_conn,
    _PERF_CONN_TTL,
    _perf_conn_lock,
    _perf_conn_get,
    _net_lock,
    _net_state,
    _MON_PAUSED,
    _net_loop,
    _NET_SAMPLE_SCRIPT,
    _net_sample_once,
    _net_fb_prev,
    _net_loop_fallback,
    net_sampler_start,
    _net_ensure_async,
    _parse_linkspeed,
    _NET_META_SCRIPT,
    _net_adapters_cache,
    _net_adapters_lock,
    net_adapters_all,
    net_adapters,
    _NET_VIRTUAL_KEYS,
    _net_is_virtual,
    _pick_primary,
    _net_norm,
    _net_span_of,
    _match_net_instance,
    net_info,
    wifi_status,
    hosts_file,
    hosts_read,
    hosts_default_text,
    hosts_parse,
    hosts_render,
    hosts_status,
    hosts_write,
    hosts_apply_toggle,
    hosts_add_group,
    hosts_restore_default,
    net_longtest_stats,
)

from services.disk import (
    UNINSTALL_ROOTS,
    _SOFTWARE_CACHE,
    _KB_RE,
    _uninst_exe_missing,
    list_software,
    parse_uninstall_cmd,
    _in_use_dirs,
    _IN_USE_CACHE,
    _IMMUNE_DIRS,
    _DRIVE_ROOT_PROTECTED,
    _never_delete_paths,
    _NEVER_DELETE,
    _PROTECT_PREFIXES,
    _is_protected_dir,
    _parse_nvme_smart,
    _nvme_smart,
    _ata_taskfile,
    _ata_scsi_cdb,
    _parse_ata_smart,
    _parse_ata_thresholds,
    _ata_smart,
    _ata_smart_via_ata,
    _ata_smart_via_scsi,
    _DISK_SMART,
    _disk_health_verdict,
    disk_health_history,
    _disk_hist_append,
    _smart_hist_path,
    smart_history,
    smart_trend,
    disk_smart,
    disk_smart_last_error,
    _age_cutoff,
    dir_size,
    recycle_bin_size,
    DEFAULT_SCAN_ROOTS,
    _KNOWN_FOLDER_NAMES,
    _DRIVE_ROOT_RE,
    _scan_roots,
    file_hash,
    empty_dirs_scan,
    duplicate_files_scan,
    folder_usage,
    squarify_layout,
    dir_tree_usage,
    _DRIVE_FIXED,
    list_drives,
)

from services.rename import (
    apply_rules,
    plan_conflicts,
    execute_rename,
    write_map,
    load_map,
    undo_rename,
    dir_entry,
    dir_rename_allowed,
    DIR_RENAME_RECURSIVE_BLOCK,
)


# ---- 惰性门面：services.httpd 会把 http.server → socket/ssl/email 拖进启动路径 ----
# 实测 import server 时这一条静态 import 就要 ~90ms，而 httpd 只在「跑 python server.py」
# 或显式取 S.Handler / S.WEB 等符号时才需要。用模块级 __getattr__（PEP 562）按需 import，
# 保持 S.Handler / S.main / S.WEB / S.MIME / S.HOST / S.PORT 这些既有调用方零改动。
_HTTPD = None


def _httpd():
    global _HTTPD
    if _HTTPD is None:
        import services.httpd as _m
        _HTTPD = _m
    return _HTTPD


_HTTPD_NAMES = frozenset(("Handler", "main", "WEB", "MIME", "HOST", "PORT"))


def __getattr__(name):
    if name in _HTTPD_NAMES:
        return getattr(_httpd(), name)
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


from services.journal import (
    journal_load,
    journal_save,
    snapshot_and_apply,
    restore_rules,
)

# 1.8 高难档（H1~H5）：规则库在线更新 / 体检闭环 / 场景模式 / 定时自动化 / 历史趋势
from services.ruleupdate import (
    local_rules_info as rules_local_info,
    validate_rules as rules_validate,
    check_rules_update as rules_check_update,
    apply_rules_update as rules_apply_update,
)
from services.healthloop import (
    health_loop_fix,
    health_loop_last,
    health_loop_rollback,
    health_loop_report_md,
)
from services.scenes import (
    scene_list,
    scene_active,
    scene_apply,
    scene_exit,
)
from services.automation import (
    automation_tasks,
    automation_save,
    automation_run_now,
    automation_run_task,
    automation_tick,
    automation_next_run,
)
from services.trend import (
    trend_sample,
    trend_read,
    trend_summary,
)
# Defender 完整修复（1.8 续）：清阻断值 / 服务复位 / 策略清理（含临时 SYSTEM 步骤）
from services.defender_repair import (
    defender_repair_scan,
    defender_repair_apply,
    defender_repair_system_fix,
)

# 撤销中心（1.6 / R05）：批次索引 + 适配器表。**只记账，不自己写系统** ——
# 所有还原都转发到上面这些既有函数，写回逻辑只存在一份。
# 两套名字都导出：短名（设计文档 §3.1 的 `batch_begin`）与长名
# （页面里更易读的 `history_batch_begin`），谁都不用记另一套。
from services.history import (
    batch_begin,
    batch_add,
    batch_commit,
    history_batch_begin,
    history_batch_add,
    history_batch_commit,
    history_record,
    history_list,
    history_probe,
    batch_undo,
    undo_all,
)

# 验机报告（1.6 / R03）：只读采集 + 电池 + 三档结论 + 导出。
from services.inspect import (
    collect as inspect_collect,
    judge as inspect_judge,
    battery_info as inspect_battery,
    battery_history,
    fmt_text as inspect_fmt_text,
    report_html as inspect_report_html,
    report_md as inspect_report_md,
    inspect_history,
    inspect_compare,
    _verdict_from_collect as inspect_verdict_from_collect,
    capacity_mismatch_text as inspect_capacity_mismatch,
)


from services.backup import (
    _SOFT_SNAP,
    snapshot_before,
    snapshot_get,
    _REG_HIVE_BY_NAME,
    _REG_TYPE_BY_NAME,
    _unreg_escape,
    parse_reg_file,
    reg_backups_list,
    reg_backups_any,
    reg_backup_restore,
    _OWN_ROOT,
    _OWN_MAX_DEPTH,
    _OWN_MAX_KEYS,
    _REG_NAME_BY_ID,
    _own_dump_key,
    own_state_export,
    PROFILE_FORMAT,
    PROFILE_INCLUDES,
    PROFILE_EXCLUDES,
    profile_build,
    profile_normalize,
    profile_backup_current,
    own_state_import,
)

from services.update import (
    GITHUB_REPO,
    GITHUB_RELEASES_URL,
    GH_API_PATH,
    GITHUB_API_LATEST,
    GH_API_MIRRORS,
    GH_README_MIRRORS,
    GH_BRANCHES,
    GITEE_REPO,
    GITEE_BRANCH,
    GITEE_RAW,
    GITEE_API,
    gitee_repo,
    LOCAL_PROXY_PORTS,
    _PROXY_CACHE,
    _PROXY_LOCK,
    _net_log,
    local_proxies,
    _gh_get,
    _ver_from_readme,
    check_update,
)

from services.software import (
    UNINSTALL_ROOTS,
    _SOFTWARE_CACHE,
    _KB_RE,
    _uninst_exe_missing,
    list_software,
    parse_uninstall_cmd,
)


from services.sysctl import (
    _task_split,
    set_startup_enabled,
    service_create,
    startup_create,
    task_create,
    remove_uwp_apps,
    set_service,
    set_task,
    _svc_start,
    _svc_set_start_scm,
    _svc_set_start,
    _UPDATE_SVCS,
    _UPD_POL_KEY,
    _UPD_AU_KEY,
    _UPD_UX_KEY,
    _PAUSE_END_KEYS,
    _PAUSE_ALL_KEYS,
    set_update,
    _DEF_POL,
    _DEF_RT_KEY,
    _DEF_RT_VALUE,
    _DEF_SVCS,
    _DEF_COMPONENTS,
    _DEF_SELF_HEAL,
    _DEF_TASKS,
    _DEF_MAIN_KEY,
    _DEF_SNAP,
    _mp_run,
    _mp_ok,
    _def_snapshot_save,
    _def_snapshot_restore_values,
    set_defender,
    _process_image_path,
    _rm_get_list,
    kill_processes,
    trim_process,
    trim_all,
    _REC_ROOT,
    _REC_KINDS,
    _REC_MAX,
    _REC_SKIP_TASKS,
    _rec_ident,
    _rec_label,
    disabled_record_label,
    disabled_records,
    _rec_save,
    disabled_record_add,
    disabled_record_del,
    _startup_already_off,
    _task_state_map,
    disabled_records_pending,
    disabled_records_apply,
    _CLSID_ROOTS,
    disable_component,
    _copy_tree,
    _SRP_OK,
    _SRP_NOTFOUND,
    _SRP_ERR,
    _rp_first_error,
    _RP_ERR_ZH,
    _rp_zh,
    _rp_run,
    _open_process,
    _FEATURE_RISK,
    _FEATURE_DESC,
    feature_desc,
    optional_features,
    set_optional_feature,
)


from services.uninstall import (
    _NV_LOCK,
    _CPU_TEMP_LOCK,
    _MSI_GUID_RE,
    _UNINST_MIN_LEN,
    uninstall_software,
    _SKIP_ENTRIES,
    _REG_DEL_RULES,
    _UNINST_ROOTS,
    _LEFTOVER_KEEP,
    leftover_scan,
    residual_scan,
    residual_clean,
    _PROC_DIR_CACHE,
    _LEFTOVER_ROOTS,
    _LEFTOVER_EXTRA_SKIP,
    orphan_scan,
    ignore_load,
    ignore_add,
    ignore_add_item,
    ignore_remove,
    _PROC_PREV,
    _NV_CACHE,
    _NV_TTL,
    _GPU_ENGINE_TYPES,
    _gpu_conn,
    _GPU_CONN_TTL,
    _gpu_conn_lock,
    _GPU_BY_PID,
    _FAST_SCRIPT,
    _tz_conn,
    _TZ_TTL,
    _tz_lock,
    _HI_TZ,
    _RAW_TZ,
    _CPU_TEMP_CACHE,
    _CPU_TEMP_TTL,
    _CPU_TEMP_HIST,
    _CPU_TEMP_EMA,
    _sampler,
)


from services.cleanup import (
    JUNK_RECYCLE,
    clean_junk,
    hiber_state,
    hiber_set,
    evtlog_size,
    shred_files,
    delete_paths,
    reg_delete_tree,
    registry_issue_clean,
    shader_cache_scan,
    shader_cache_clean,
    SHADER_CACHE_DIRS,
)

# 反作弊组件（服务 / 内核驱动）停用与还原（参考 anticheat-switchboard 的保守做法）
from services.anticheat import (
    anticheat_scan,
    anticheat_disable,
    anticheat_restore,
    anticheat_uninstall,
    anticheat_uninstall_plan,
    anticheat_quarantine_list,
    anticheat_quarantine_delete,
    anticheat_quarantine_restore,
    anticheat_resume_check,
    anticheat_resume_run,
    QUAR_ROOT as ANTICHEAT_QUAR_ROOT,
    ANTICHEAT_CATALOG as ACC_CATALOG,
)


from services.contextmenu import (
    CM_SCOPES,
    CM_STORE,
    CM_RECORD,
    _WINROOT,
    context_menu_disable,
    context_menu_enable,
    SHELL_SUFFIX,
    SHELL_SCOPES,
    SENDTO_DIRS,
    SENDTO_DISABLED,
    OPENWITH_SUB,
    context_shell_toggle,
    context_shell_delete,
    context_sendto_toggle,
    context_openwith_delete,
    context_menu_all,
    context_menu_backup_all,
    shortcut_rebuild,
    context_custom_list,
    context_custom_install,
    context_custom_uninstall,
)

from services.service_levels import level_of as service_level, startup_level
from services.wupdate import (
    wu_diag as wu_update_diag,
    wu_explain,
    esp_fix as wu_esp_fix,
    residue_clean as wu_residue_clean,
    classify_stage as wu_stage,
    parse_setupact as wu_parse_setupact,
    analyze_diag as wu_analyze_diag,
)
from services.sysfix import (
    fix_print_queue as print_queue_fix,
    fix_audio_service as audio_service_fix,
    fix_time_sync as time_sync_fix,
    fix_icon_cache as icon_cache_fix,
    fix_font_cache as font_cache_fix,
    fix_dism_sfc_wizard as dism_sfc_wizard,
    diag_crash_reboot as crash_reboot_diag,
    scan_critical_disabled as critical_services_scan,
    fix_critical_services as critical_services_fix,
)
from services.sysfix_ext import (
    scan_file_assoc as file_assoc_scan,
    fix_file_assoc as file_assoc_fix,
    scan_path_env as path_env_scan,
    fix_path_env as path_env_fix,
    chkdsk_scan,
    scan_winre as winre_scan,
    fix_winre as winre_fix,
)

from services.sysfix_adv import (
    adv_diag_all as adv_diag_readonly,
    diag_wmi_state as wmi_state_diag,
    diag_bcd_state as bcd_state_diag,
    diag_acl_state as acl_state_diag,
    diag_update_tasks_state as upd_tasks_diag,
)

# 运行环境检测（DirectX / VC++ / .NET / WebView2 等，只读）
from services.runtime_env import (
    runtime_env_check,
    STATE_LABEL as RUNTIME_STATE_LABEL,
)


from services.power import (
    cpu_set_plan,
    POWER_TEMPLATES,
    _GUID_RE,
    power_plan_activate_template,
    power_plan_delete,
    power_plans_states,
    reset_power_defaults,
    _POW_MAX_FILES,
    _POW_MAX_DEPTH,
    power_plan_scan_dirs,
    power_plan_scan_pow,
    power_plan_candidates,
    power_plan_import_pow,
    _EPP_GUID,
    _PROC_SUB,
    _PROC_GUIDS,
    cpu_set_state,
    set_process_affinity,
    set_process_affinity_cores,
    restore_process_affinity,
    detect_busy_thread,
    set_thread_affinity,
    set_process_memory_priority,
    set_process_io_priority,
    release_working_set,
    release_working_set_all,
    power_action,
    power_cancel,
    _CPMINCORES_GUID,
    core_parking_get,
    core_parking_set,
    core_parking_restore,
    cpu_idle_get,
    cpu_idle_set,
    cpu_idle_restore,
    cpu_boost_get,
    cpu_boost_set,
    cpu_boost_restore,
    cpu_idle_threshold_get,
    cpu_idle_threshold_set,
    cpu_idle_threshold_restore,
    sleep_timeout_get,
    sleep_timeout_set,
    sleep_timeout_restore,
    disk_idle_get,
    disk_idle_set,
    disk_idle_restore,
)

from services.guard import (
    PROTECTED_PROCS,
    is_protected,
)


from services.gpu import (
    CRITICAL_SERVICES,
    _GPU_VIDEO,
    _GPU_ENUM,
    _GPU_VALUE_KEYS,
    _GPU_NEVER_TOUCH,
    _GPU_BACKUP_FILE,
    gpu_alias_apply,
    gpu_alias_restore,
    nv_block_autoreinstall,
    nv_reg_clean,
    nv_reg_values_clean,
    nv_filter_clean,
    nv_dirs_clean,
    nv_companion_clean,
)


from services.driver import (
    driver_package_backup,
    driver_package_delete,
    driver_backup_selected,
    driver_delete_selected,
    driver_restore_from,
)


from services.oem import (
    OEM_SUB,
    OEM_PATH,
    OEM_FIELDS,
    OEM_FIELD_MAX,
    OEM_JSON,
    oem_apply,
)
from services.snapshot import (
    snapshot_capture,
    snapshot_list,
    snapshot_restore,
    snapshot_delete,
)




def migrate_legacy_layout():
    """把 1.4 及更早版本散在程序根目录的数据搬进 `WinToolbox_Data\\`。

    旧布局：`<程序目录>\\settings.json`、`gpu_alias_backup.json`、
            `backup\\{uninstall\\*.reg, policy_*.reg, *.json}`、
            `data\\{journal.json, defender_orig.json, update_check.log}`

    三条硬规则：
      · **只搬不删** —— 目标已存在就跳过（绝不覆盖用户已有的更新数据）；
      · **逐项容错** —— 某一项失败不影响其余项，失败信息原样返回；
      · **空壳才收** —— 旧目录搬空后才删，还有内容就原样留着。

    幂等：跑第二次时源已不存在，什么都不做。返回 `(搬了几项, [错误说明])`。
    """
    moved, errs = 0, []
    plan = [(os.path.join(APP_DIR, "settings.json"),
             os.path.join(CFG_DIR, "settings.json")),
            (os.path.join(APP_DIR, "gpu_alias_backup.json"),
             os.path.join(BK_GPU, "gpu_alias_backup.json"))]

    legacy_backup = os.path.join(APP_DIR, "backup")
    legacy_data = os.path.join(APP_DIR, "data")
    try:
        if os.path.isdir(legacy_backup):
            for nm in os.listdir(legacy_backup):
                src = os.path.join(legacy_backup, nm)
                if os.path.isdir(src):
                    # 旧结构下只可能有一个子目录：backup\uninstall\
                    if nm.lower() != "uninstall":
                        continue
                    for f in os.listdir(src):
                        plan.append((os.path.join(src, f),
                                     os.path.join(BK_REGISTRY, f)))
                    continue
                low = nm.lower()
                if low.endswith(".reg"):
                    dst = os.path.join(BK_REGISTRY, nm)
                elif low == "context_menu.json":
                    dst = os.path.join(BK_CONTEXT, nm)
                else:
                    dst = os.path.join(BK_PROFILE, nm)
                plan.append((src, dst))
        if os.path.isdir(legacy_data):
            for nm in os.listdir(legacy_data):
                src = os.path.join(legacy_data, nm)
                if not os.path.isfile(src):
                    continue
                dst_dir = LOG_DIR if nm.lower().endswith(".log") else DATA
                plan.append((src, os.path.join(dst_dir, nm)))
    except OSError as e:
        errs.append("枚举旧目录失败：%s" % e)

    for src, dst in plan:
        try:
            if not os.path.exists(src) or os.path.exists(dst):
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
            moved += 1
        except Exception as e:
            errs.append("%s → %s：%s" % (src, dst, e))

    # 搬空的旧目录才收掉（还留着东西就原样保留，绝不连带删除用户数据）
    for d in (os.path.join(legacy_backup, "uninstall"), legacy_backup, legacy_data):
        try:
            if os.path.isdir(d) and not os.listdir(d):
                os.rmdir(d)
        except OSError:
            pass
    return moved, errs

































# ---- 进程句柄 / 工作集 API：必须显式声明签名（64 位下的两个经典坑）----
#    （argument 2），内存整理整条链路全废；
# 2) 不声明 restype 时 OpenProcess 返回的 64 位句柄被按「有符号 32 位」解析，
#    高位句柄会被截断成负数（CloseHandle/SetProcessWorkingSetSize 随即失败）。
_k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_k32.OpenProcess.restype = ctypes.c_void_p
_k32.GetCurrentProcess.restype = ctypes.c_void_p
_k32.SetProcessWorkingSetSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t,
                                          ctypes.c_size_t]
_k32.SetProcessWorkingSetSize.restype = wt.BOOL
_k32.CloseHandle.argtypes = [ctypes.c_void_p]
_k32.CloseHandle.restype = wt.BOOL

# ---- 其余「返回/接收句柄」的 kernel32 调用：同样必须显式声明 ----
# 这一类漏声明的后果都是静默的：句柄被截断 → 调用失败 → 只看返回值的代码
# 以为「这台机器不支持」，界面上表现为"功能莫名其妙不生效"。
_k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
_k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
_k32.OpenThread.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_k32.OpenThread.restype = ctypes.c_void_p
_k32.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
_k32.SetProcessAffinityMask.restype = wt.BOOL
_k32.SetThreadAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
_k32.SetThreadAffinityMask.restype = ctypes.c_size_t
_k32.GetProcessAffinityMask.argtypes = [ctypes.c_void_p,
                                        ctypes.POINTER(ctypes.c_size_t),
                                        ctypes.POINTER(ctypes.c_size_t)]
_k32.GetProcessAffinityMask.restype = wt.BOOL
_k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wt.DWORD, wt.LPWSTR,
                                            ctypes.POINTER(wt.DWORD)]
_k32.QueryFullProcessImageNameW.restype = wt.BOOL

# INVALID_HANDLE_VALUE：restype 声明成 c_void_p 后，失败返回的是
# 0xFFFFFFFFFFFFFFFF 而不是 -1 —— 老式 `snap == -1` 判断会漏掉，
# 于是拿着无效句柄继续枚举（结果是空列表，白跑一轮）。
_INVALID_HANDLE = 0xFFFFFFFFFFFFFFFF



_GPU_AGG_LOCK = threading.Lock()


















# GetTickCount64 返回 ULONGLONG，ctypes 默认按「有符号 32 位」解析 ——
# 连续开机超过 24.8 天就会变成负数，界面上的运行时长直接读不出来。
_k32.GetTickCount64.restype = ctypes.c_ulonglong








































# optimize rules engine
def load_rules():
    with open(RULES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)["rules"]


def load_rules_with_state():
    """Return rules with a real `state` field = whether the system already
    matches the optimized value (used by the UI to pre-read current settings)."""
    rules = load_rules()
    for r in rules:
        r["state"] = rule_state(r)
    return rules


def optimize_applied_list():
    """本机**当前已生效**的优化项（`rule_state()` 实时读系统判定，不靠记录）。
    """
    out = []
    for r in load_rules():
        try:
            if rule_state(r) is True:
                out.append({"id": r["id"], "name": r.get("name", r["id"]),
                            "category": r.get("category", ""),
                            "risk": r.get("risk", "safe")})
        except Exception:
            continue          # 单条规则读失败不影响其余（也不谎报它已生效）
    return out


def optimize_profile_ids():
    """配置档案里只存 id 列表（体积小，且规则库随程序走）。"""
    return [x["id"] for x in optimize_applied_list()]


def optimize_missing(ids):
    """档案里带了的优化项里，本机**还没生效**的那些（返回完整规则项）。
    """
    want = {str(i) for i in (ids or [])}
    if not want:
        return []
    out = []
    for r in load_rules():
        if r["id"] not in want:
            continue
        try:
            st = rule_state(r)
        except Exception:
            st = None
        if st is not True:
            out.append(r)
    return out




def rule_state(rule):
    """Return True if the rule currently reads as 'already optimized'.
    """
    ck = rule.get("checkKey")
    if not ck:
        return None
    mode = rule.get("match") or "eq"
    want = rule.get("optimizedValue")

    def hit(key, value, data_want):
        if not key:
            return False
        ex, _t, d = reg_read(key, value)
        if data_want is None:
            return not ex                     # 期望「值不存在」
        if not ex:
            return False
        return _val_match(d, data_want, mode)

    if hit(ck, rule.get("checkValue", ""), want):
        return True
    for alt in rule.get("altChecks") or []:
        try:
            if hit(alt.get("key"), alt.get("value", ""), alt.get("data")):
                return True
        except Exception:
            continue
    return False




def apply_op(op, reverse=False):
    """执行一条写入操作，返回 (是否成功, 错误信息)。

    关键：必须真实反映结果。早期版本无论成败都返回 True，
    导致 UI 显示"已应用"但系统其实没改 —— 即"保存了没生效"。
    """
    kind = op.get("op")
    try:
        if kind == "reg_set":
            path, value, typ = op["key"], op["value"], op.get("type", "REG_DWORD")
            if reverse:
                if op.get("restoreType") == "delete":
                    ok = reg_delete(path, value)
                    return ok, "" if ok else "删除失败: %s\\%s" % (path, value)
                reg_write(path, value, op.get("restoreType", typ), op.get("restoreData", 0))
            else:
                data = op["data"]
                if op.get("merge"):
                    # 复合字符串合并写入：只替换/追加本段，保留用户已有的其它参数
                    _ex, _t, cur = reg_read(path, value)
                    data = _merge_kv_string(cur, data)
                reg_write(path, value, typ, data)
            return True, ""
        if kind == "reg_del":
            if reverse:
                reg_write(op["key"], op["value"], op.get("type", "REG_DWORD"), op.get("data", 0))
                return True, ""
            ok = reg_delete(op["key"], op["value"])
            return ok, "" if ok else "删除失败: %s\\%s" % (op["key"], op.get("value", ""))
        if kind == "svc":
            name = op["name"]
            start = op.get("restoreStart", 3) if reverse else op.get("start", 4)
            key = "HKLM\\SYSTEM\\CurrentControlSet\\Services\\" + name
            # 先确认服务真实存在（reg add 会凭空造出假键，让用户以为改成功了）
            ex, _t, _d = reg_read(key, "ImagePath")
            if not ex:
                return False, "服务 %s 不存在，已跳过" % name
            rc, out = run(["reg", "add", key, "/v", "Start",
                           "/t", "REG_DWORD", "/d", str(start), "/f"])
            if rc != 0:
                return False, (out or "").strip()[:120] or "服务 %s 设置失败" % name
            # 读回确认
            ex2, _t2, d2 = reg_read(key, "Start")
            if not (ex2 and int(d2) == int(start)):
                return False, "服务 %s Start 未生效（当前 %r，目标 %r）" % (name, d2, start)
            # 目标为禁用(4)：若服务正在运行，主动停止让改动立即生效
            if int(start) == 4 and not reverse:
                run(["sc", "stop", name], timeout=15)
            return True, ""
        if kind == "hiber":
            # 休眠开关必须走 powercfg（直接改注册表不会删 hiberfil.sys，旧规则
            # 只写 HibernateEnabled=0 却宣称「释放 C 盘 hiberfil.sys」，名不副实）
            on = bool(op.get("on"))
            if reverse:
                on = not on
            r = hiber_set(on)
            return bool(r.get("ok")), r.get("msg") or ""
        return False, "unknown op"
    except PermissionError:
        # 已是管理员还报 PermissionError = 该键受系统保护（ACL 只读 / 篡改防护），
        # 别再一律写「请以管理员身份运行」误导用户（2026-12-31 用户反馈）。
        _t = op.get("key", op.get("name", ""))
        if is_admin():
            return False, ("被系统保护拒绝写入（已是管理员，不是权限不够）：%s"
                           % _t)
        return False, "权限不足（请以管理员身份运行）: %s" % _t
    except FileNotFoundError:
        return False, "路径不存在: %s" % op.get("key", "")
    except OSError as e:
        return False, "系统错误: %s" % str(e)[:100]
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, str(e)[:100])





















def invalidate_software_cache():
    """清空「已安装程序」的内存缓存，强制下次 list_software() 重读注册表。

    为什么需要：`list_software(force=False)` 命中 `_SOFTWARE_CACHE` 就直接回放旧
    数据。页面的 `sess_invalidate()` 只清自己那层 `run_cached` 缓存，**清不到这里**
    —— 于是「点刷新按钮，列表纹丝不动」，用户以为刷新是假的。
    """
    _SOFTWARE_CACHE["data"] = None
















def _no_gui():
    return bool(os.environ.get("WTB_NO_BROWSER"))


def open_dir(path):
    """在资源管理器里打开目录（给的是文件则打开其所在目录）。返回 True/False。"""
    p = os.path.expandvars((path or "").strip().strip('"'))
    if not p:
        return False
    target = p if os.path.isdir(p) else os.path.dirname(p)
    if not (target and os.path.isdir(target)):
        return False
    try:
        if not _no_gui():
            os.startfile(target)                    # noqa: S606  Windows 专有
        return True
    except Exception:
        return False


def open_url(url):
    """用默认浏览器打开链接（也支持 ms-windows-store: 之类的自定义协议）。"""
    u = (url or "").strip()
    if not u:
        return False
    if not re.match(r"^[a-z][a-z0-9+.\-]*:", u, re.I):     # 无协议头 → 补 https
        u = "https://" + u
    try:
        if not _no_gui():
            webbrowser.open(u)
        return True
    except Exception:
        return False


def google_search(text):
    from urllib.parse import quote
    return open_url("https://www.google.com/search?q=" + quote(text or ""))


def open_store(name):
    """在 Microsoft Store 里搜索该程序。"""
    from urllib.parse import quote
    return open_url("ms-windows-store://search/?query=" + quote(name or ""))


def _user_reg_root_label():
    """regedit 的 LastKey 前缀：简中是「计算机」、繁体是「電腦」、其它是「Computer」。
    """
    try:
        lang = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        if lang in (0x0804, 0x1004):        # zh-CN / zh-SG
            return "计算机"
        if (lang & 0x3ff) == 0x04:          # zh-TW / zh-HK / zh-MO
            return "電腦"
    except Exception:
        pass
    return "Computer"


def open_regedit(key_path):
    """打开注册表编辑器并定位到指定键。
    """
    if winreg is None or not key_path:
        return False
    hive_s, _, rest = key_path.partition("\\")
    root_name = _HIVE_NAMES.get(hive_s)
    if not rest or not root_name:
        return False
    if _no_gui():                       # 测试模式：不写注册表、不启动 regedit
        return True
    full = "%s\\%s\\%s" % (_user_reg_root_label(), root_name, rest)
    try:
        with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Applets\Regedit",
                0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, "LastKey", 0, winreg.REG_SZ, full)
    except OSError:
        pass
    try:
        subprocess.Popen(["regedit.exe", "-m"])
        return True
    except Exception:
        return False


def run_detached(cmd):
    """启动程序但不等待（用于「修改 / 修复安装」）。返回 (ok, msg)。"""
    exe, args = parse_uninstall_cmd(cmd or "")
    if not exe:
        return False, "该程序没有提供「修改 / 修复」命令。"
    if not os.path.exists(exe):
        return False, "找不到程序：%s" % exe
    try:
        if not _no_gui():
            subprocess.Popen('"%s" %s' % (exe, args))
        return True, "已启动：%s" % os.path.basename(exe)
    except Exception as e:
        return False, "启动失败：%s" % e




def force_remove_entry(key_path):
    """强制移除程序的 Uninstall 条目。
    """
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表。"}
    hive_s, _, rest = (key_path or "").partition("\\")
    if not rest:
        return {"ok": False, "msg": "无效的注册表路径。"}
    if "\\uninstall\\" not in (rest.lower() + "\\"):
        return {"ok": False, "msg": "出于安全考虑，只能移除 Uninstall 列表下的条目。"}
    root = {"HKLM": winreg.HKEY_LOCAL_MACHINE,
            "HKCU": winreg.HKEY_CURRENT_USER}.get(hive_s)
    if root is None:
        return {"ok": False, "msg": "不支持的注册表根：%s" % hive_s}
    if _reg_delete_tree(root, rest):
        _SOFTWARE_CACHE["data"] = None              # 列表已变，下次 refresh 重读
        return {"ok": True, "msg": "已移除条目：%s" % key_path}
    return {"ok": False, "msg": "删除失败（可能需要管理员权限，或该条目已被移除）。"}








def _msi_guid(cmd):
    m = _MSI_GUID_RE.search(cmd or "")
    return m.group(0).upper() if m else ""


def _arp_key_exists(key_path):
    """该程序的 Uninstall 注册表键是否还在（64/32 位视图都试）。"""
    if not key_path or winreg is None:
        return True                       # 判断不了 → 当作还在，不误报"已完成"
    hive_s, _, rest = (key_path or "").partition("\\")
    root = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER,
            "HKCR": winreg.HKEY_CLASSES_ROOT, "HKU": winreg.HKEY_USERS}.get(hive_s)
    if root is None or not rest:
        return True
    for flag in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(root, rest, 0, winreg.KEY_READ | flag):
                return True
        except OSError:
            continue
    return False






def _uninst_window_alive(name, install_dirs=()):
    """有没有「属于这个程序」的可见顶层窗口 —— 卸载界面还开着就返回 True。

    为什么需要这个：卸载器常见「launcher 形态」—— Uninstall.exe 起一个子进程
    显示 GUI 后**自己立刻退出**。这时 Popen 句柄已有返回码、进程名也匹配不到了，
    光看进程会误判成「已关闭」，于是刚弹出界面就提示「似乎取消了卸载」
    （希沃 EasiNote5 实测如此）。窗口才代表「用户还在用它」。

    判定顺序（任一命中即算「还开着」）：
      1. 归一化后标题与归一化后程序名**相等**（任何长度都认，最硬的证据）；
      2. 归一化后**双向包含**，且较短一方 ≥ 3 个字符（「确定要卸载希沃白板？」
         这类标题也算命中，它就是它的卸载窗口）；
      3. 传了 install_dirs 时，窗口所属进程的 exe 落在安装目录内（最准的一条）。
         这条与 `_uninst_procs_alive` 的目录判据同口径，不引入新的误判风险。
    """
    if os.name != "nt" or not name:
        return False
    _kw = _uninst_norm_name(name)
    dirs = [os.path.normcase(os.path.abspath(d)) for d in (install_dirs or ()) if d]
    if not _kw and not dirs:
        return False                             # 没有任何可匹配的线索 → 不阻塞
    try:
        import ctypes as _ct
        _u32 = _ct.windll.user32
        _hit = []
        _img_cache = {}                          # pid → 归一化 exe 路径（省重复查询）

        def _pid_exe(pid):
            if pid in _img_cache:
                return _img_cache[pid]
            try:
                px = _process_image_path(pid) or ""
            except Exception:                    # noqa: BLE001
                px = ""
            px = os.path.normcase(os.path.abspath(px)) if px else ""
            _img_cache[pid] = px
            return px

        def _in_dirs(pid):
            px = _pid_exe(pid)
            if not px:
                return False
            for d in dirs:
                if px == d or px.startswith(d + os.sep):
                    return True
            return False

        def _cb(hwnd, _lp):
            try:
                if not _u32.IsWindowVisible(hwnd):
                    return True
                _n = _u32.GetWindowTextLengthW(hwnd)
                if _n <= 0:
                    return True
                _buf = _ct.create_unicode_buffer(_n + 1)
                _u32.GetWindowTextW(hwnd, _buf, _n + 1)
                _t = _uninst_norm_name(_buf.value)
                if not _t:
                    return True
                # ① 归一化后相等：程序名「希沃白板 5」↔ 标题「希沃白板」
                if _kw and _t == _kw:
                    _hit.append(_t)
                    return False                 # 找到一个就够，停止枚举
                # ② 归一化后双向包含（较短一方 ≥ 3 才认，避免 "QQ"/"5" 误命中）
                if (_kw and len(_t) >= _UNINST_MIN_LEN
                        and len(_kw) >= _UNINST_MIN_LEN
                        and (_kw in _t or _t in _kw)):
                    _hit.append(_t)
                    return False
                # ③ 窗口所属进程的 exe 在安装目录里 → 这就是它的窗口
                if dirs:
                    _pv = _ct.c_ulong(0)
                    _u32.GetWindowThreadProcessId(hwnd, _ct.byref(_pv))
                    _pid = int(_pv.value or 0)
                    if _pid and _in_dirs(_pid):
                        _hit.append("pid:%d" % _pid)
                        return False
            except Exception:                    # noqa: BLE001
                pass
            return True

        _PROC = _ct.WINFUNCTYPE(_ct.c_bool, _ct.c_void_p, _ct.c_void_p)
        _u32.EnumWindows(_PROC(_cb), 0)
        return bool(_hit)
    except Exception:                            # noqa: BLE001
        return False


def _uninst_procs_alive(exe="", install_dirs=(), extra_names=(), proc=None,
                        match_name=True):
    """卸载程序是否还在运行 —— 判定「用户关掉自带卸载程序了没有」。
    """
    if proc is not None:
        try:
            if proc.poll() is None:
                return True
        except Exception:
            pass
    want_exe = os.path.basename(exe or "").lower() if match_name else ""
    dirs = [os.path.normcase(os.path.abspath(d)) for d in (install_dirs or ()) if d]
    names = {str(n).lower() for n in extra_names if n} if match_name else set()
    if not want_exe and not dirs and not names:
        return False                       # 没有可匹配的线索 → 不阻塞
    try:
        procs = procs_fast(limit=300)
    except Exception:
        return False                       # 拿不到进程表 → 不阻塞（宁可早扫）
    for pr in procs:
        nm = (pr.get("name") or "").lower()
        px = os.path.normcase(os.path.abspath(pr.get("exe") or "")) if pr.get("exe") else ""
        if want_exe and nm == want_exe:
            return True
        if nm in names:
            return True
        if px and dirs:
            for d in dirs:
                if px == d or px.startswith(d + os.sep):
                    return True
    return False














def _walk2(base, depth=2):
    """产出 base 下最多 depth 层的条目 (path, level)，跳过系统目录。"""
    stack = [(base, 0)]
    while stack:
        cur, lv = stack.pop()
        try:
            names = os.listdir(cur)
        except OSError:
            continue
        for nm in names:
            if nm.lower() in _SKIP_ENTRIES:
                continue
            fullp = os.path.join(cur, nm)
            yield fullp, lv + 1
            if lv + 1 < depth and os.path.isdir(fullp) and not os.path.islink(fullp):
                stack.append((fullp, lv + 1))


def _scan_reg_products(full, words, cap):
    """HKLM / HKCU 的 SOFTWARE（含 WOW6432Node）两层内的厂商/产品键。"""
    out = []
    targets = [(winreg.HKEY_LOCAL_MACHINE, "HKLM", r"SOFTWARE"),
               (winreg.HKEY_LOCAL_MACHINE, "HKLM", r"SOFTWARE\WOW6432Node"),
               (winreg.HKEY_CURRENT_USER, "HKCU", r"SOFTWARE")]
    for root, hive, sub in targets:
        try:
            k = winreg.OpenKey(root, sub, 0, winreg.KEY_READ)
        except OSError:
            continue
        try:
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    lv1 = winreg.EnumKey(k, i)
                except OSError:
                    continue
                if lv1.lower() in _SKIP_ENTRIES:
                    continue
                p1 = sub + "\\" + lv1
                if _res_hit(lv1, full, words):
                    out.append({"hive": hive, "path": p1, "tag": "厂商键"})
                    if len(out) >= cap:
                        return out
                    continue                  # 命中一层就不再下探
                try:
                    with winreg.OpenKey(k, lv1) as sk:
                        for j in range(winreg.QueryInfoKey(sk)[0]):
                            try:
                                lv2 = winreg.EnumKey(sk, j)
                            except OSError:
                                continue
                            if _res_hit(lv2, full, words):
                                out.append({"hive": hive, "path": p1 + "\\" + lv2,
                                            "tag": "产品键"})
                                if len(out) >= cap:
                                    return out
                except OSError:
                    continue
        finally:
            winreg.CloseKey(k)
    return out


def _scan_reg_arp(full, words, cap):
    """四处「已安装程序」列表里的残留项（按 DisplayName 匹配）。"""
    out = []
    for hive, sub, flag in UNINSTALL_ROOTS:
        root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | flag) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        key = winreg.EnumKey(k, i)
                        with winreg.OpenKey(k, key) as sk:
                            try:
                                dn = str(winreg.QueryValueEx(sk, "DisplayName")[0])
                            except OSError:
                                dn = ""
                    except OSError:
                        continue
                    if dn and _res_hit(dn, full, words):
                        out.append({"hive": hive, "path": sub + "\\" + key, "tag": "卸载项"})
                        if len(out) >= cap:
                            return out
        except OSError:
            continue
    return out


def _scan_reg_startup(full, words, cap):
    """Run / RunOnce 启动项里的残留（值名或可执行名匹配）。
    """
    out = []
    for hive, sub in STARTUP_LOCATIONS:
        root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    try:
                        vn, vd, _t = winreg.EnumValue(k, i)
                    except OSError:
                        continue
                    exe_name = os.path.basename(str(vd).strip('"').split()[0].strip('"')) \
                        if str(vd).strip() else ""
                    if _res_hit(vn, full, words) or (exe_name and
                                                     _res_hit(os.path.splitext(exe_name)[0],
                                                              full, words)):
                        out.append({"hive": hive, "path": sub, "value": vn,
                                    "tag": "启动项"})
                        if len(out) >= cap:
                            return out
        except OSError:
            continue
    return out


def _scan_reg_services(full, words, cap):
    """服务键残留（键名匹配）。勾选后可按 _REG_DEL_RULES 精确删除。"""
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services", 0, winreg.KEY_READ) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    sn = winreg.EnumKey(k, i)
                except OSError:
                    continue
                if _res_hit(sn, full, words):
                    out.append({"hive": "HKLM",
                                "path": r"SYSTEM\CurrentControlSet\Services" + "\\" + sn,
                                "tag": "服务"})
                    if len(out) >= cap:
                        break
    except OSError:
        pass
    return out




def _scan_reg_software(full, words, cap=40, publisher=""):
    """HKCU\\Software / HKLM\\SOFTWARE（含 WOW6432Node）下的**一级子键**残留。

    这是软件写设置 / 许可证 / 缓存最常见的位置，而原来的扫描只覆盖
    Uninstall / Run / Installer 这些**系统固定位置**，完全不进 Software 子树 ——
    实际效果是「文件删干净了，注册表里的配置键全留着」。

    只查一级子键（厂商名或产品名），不往下深挖：深挖误报率高，而且一级子键
    整键删除已经能带走下面所有东西。系统组件 / 运行时就靠 _LEFTOVER_KEEP 排除。
    """
    out = []
    if winreg is None:
        return out
    targets = (
        ("HKCU", winreg.HKEY_CURRENT_USER, r"Software"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"),
    )
    seen = set()
    for hive, root, base in targets:
        try:
            with winreg.OpenKey(root, base, 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                cnt = winreg.QueryInfoKey(k)[0]
                for i in range(cnt):
                    try:
                        nm = winreg.EnumKey(k, i)
                    except OSError:
                        continue
                    low = nm.lower().strip()
                    # 白名单：系统组件 / 共享运行时 / 驱动，「没有卸载登记」是正常的
                    if low in _LEFTOVER_KEEP or any(
                            low.startswith(w + " ") or low == w
                            for w in _LEFTOVER_KEEP):
                        continue
                    if not _res_hit(nm, full, words):
                        continue
                    p = base + "\\" + nm
                    sig = (hive, p.lower())
                    if sig in seen:
                        continue
                    seen.add(sig)
                    # ⚠️ 厂商级键要标低置信：HKCU\Software\Adobe 是所有 Adobe 产品
                    # 共用的，删掉会波及 PS 等其它产品。判据：子键名恰好等于发布商名，
                    # 或发布商名以它开头（如 "Adobe" vs "Adobe Systems"）。
                    _nm_low = nm.lower().strip()
                    _pub_low = (publisher or "").lower().strip()
                    _vendor = bool(_pub_low) and (
                        _nm_low == _pub_low or _pub_low.startswith(_nm_low))
                    out.append({"hive": hive, "path": p, "tag": "软件配置键",
                                "weak": _vendor})
                    if len(out) >= cap:
                        return out
        except OSError:
            continue
    return out


def _scan_reg_eventlog(full, words, cap):
    """事件日志源残留：安装程序常往 Application 日志注册源，卸载后常留下。"""
    out = []
    base = r"SYSTEM\CurrentControlSet\Services\EventLog\Application"
    if winreg is None:
        return out
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base, 0, winreg.KEY_READ) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    nm = winreg.EnumKey(k, i)
                except OSError:
                    continue
                if _res_hit(nm, full, words):
                    out.append({"hive": "HKLM", "path": base + "\\" + nm,
                                "tag": "日志源"})
                    if len(out) >= cap:
                        break
    except OSError:
        pass
    return out


def _scan_credentials(full, words, cap):
    """Windows 凭据管理器里的**登录凭据**（登录数据的典型残留位置）。
    """
    out = []
    try:
        adv = ctypes.windll.advapi32
        cnt = wt.DWORD(0)
        arr = ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))()
        if not adv.CredEnumerateW(None, 0, ctypes.byref(cnt), ctypes.byref(arr)):
            return out
        try:
            for i in range(cnt.value):
                try:
                    c = arr[i].contents
                except (ValueError, OSError):
                    continue
                target = c.TargetName or ""
                short = re.sub(r"^LegacyGeneric:target=", "", target, flags=re.I)
                if _res_hit(short, full, words) or _res_hit(target, full, words):
                    out.append({"hive": "CRED", "path": target, "kind": "cred",
                                "ctype": int(c.Type), "value": c.UserName or "",
                                "tag": "登录凭据"})
                    if len(out) >= cap:
                        break
        finally:
            adv.CredFree(arr)
    except Exception:
        pass
    return out


def _task_list_raw():
    """全量计划任务的 `(路径, 名称)` 列表。
    ⚠️ **不要用 `schtasks /query`** —— 它和 `reg.exe` / `sc.exe` 一样在
    「程序黑名单」里，会被安全策略直接拦掉（实测本机`run(["schtasks",...])`
    返回 rc=2、一个字节输出都没有）。**返回空列表还看不出是「没有任务」还是
    「被拦了」**，那是最坏的一种失败方式。

    """
    rc, out = ps("Get-ScheduledTask | ForEach-Object { "
                 "'{0}|||{1}' -f $_.TaskPath, $_.TaskName }", timeout=120)
    rows = []
    for line in (out or "").splitlines():
        p = line.strip().split("|||")
        if len(p) >= 2 and p[1]:
            rows.append((p[0] or "\\", p[1].strip()))
    return rows




def _scan_tasks(full, words, cap):
    """计划任务残留：卸载程序常在计划任务里留下自动更新 / 守护任务。
    `\\Microsoft\\...` 开头的系统任务一律跳过。"""
    out = []
    for path, name in _task_list_raw():
        # TaskPath + TaskName 拼回 schtasks 那种全名（`name` 本身可能不含路径）
        full_name = path + name
        if not name or name.lower().startswith("microsoft\\") \
                or full_name.lower().startswith("\\microsoft\\"):
            continue
        if _res_hit(name, full, words):
            out.append({"hive": "TASK", "path": full_name, "kind": "task",
                        "tag": "计划任务"})
            if len(out) >= cap:
                break
    return out


def _cred_exists(target, ctype=1):
    """该凭据是否仍在（快照复查用）。"""
    if not target:
        return False
    try:
        adv = ctypes.windll.advapi32
        p = ctypes.POINTER(_CREDENTIAL)()
        if adv.CredReadW(ctypes.c_wchar_p(target), int(ctype or 1), 0,
                         ctypes.byref(p)):
            adv.CredFree(p)
            return True
    except Exception:
        pass
    return False


def _task_exists(name):
    """该计划任务是否仍在。
    ⚠️ 这里原来是 `run(["schtasks", "/query", "/tn", name])` + `rc == 0`
    —— **`schtasks.exe` 被安全策略拦掉后 rc 恒为 2，于是这个函数恒返回
    False**。假阴性比抛异常危险得多：快照复查会把「**还在**的计划任务」
    判成「已经删干净」，于是残留扫描报告「已处理干净」，用户以为清完了。

    """
    path, tname = _task_split(name)
    if not tname:
        return False
    st, _why = _rp_run(
        "$ErrorActionPreference='Stop';"
        "try {"
        "  $t = @(Get-ScheduledTask -TaskName '%s' -TaskPath '%s'"
        "         -ErrorAction SilentlyContinue);"
        "  if (-not $t) { '%s' } else { '%s' }"
        "} catch { '%s' + $_.Exception.Message }"
        % (tname.replace("'", "''"), path.replace("'", "''"),
           _SRP_NOTFOUND, _SRP_OK, _SRP_ERR))
    return st == "ok"


def _item_exists(it):
    """快照项是否仍然存在（按 kind 分派到各自的检查方式）。"""
    kind = (it or {}).get("kind") or "reg"
    if kind == "cred":
        return _cred_exists(it.get("path"), it.get("ctype") or 1)
    if kind == "task":
        return _task_exists(it.get("path"))
    return _reg_key_exists(it.get("hive"), it.get("path"), it.get("value") or "")


def install_dir_candidates(key_path="", location="", uninstall_cmd=""):
    """多来源推断安装目录：
    InstallLocation → 注册表 Inno Setup: App Path / App Path（Inno / InstallShield
    常写这两个值）→ 卸载程序所在目录。只返回当前仍存在的目录。"""
    dirs = []
    if location:
        dirs.append(location)
    if key_path and winreg is not None:
        hive_s, _, rest = key_path.partition("\\")
        root = {"HKLM": winreg.HKEY_LOCAL_MACHINE,
                "HKCU": winreg.HKEY_CURRENT_USER}.get(hive_s)
        if root and rest:
            for flag in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(root, rest, 0, winreg.KEY_READ | flag) as k:
                        for vn in ("Inno Setup: App Path", "InstallLocation", "App Path"):
                            try:
                                dirs.append(str(winreg.QueryValueEx(k, vn)[0]))
                            except OSError:
                                pass
                    break
                except OSError:
                    continue
    try:
        exe, _a = parse_uninstall_cmd(uninstall_cmd or "")
        sysroot = os.environ.get("SystemRoot", r"C:\Windows").lower()
        if exe and os.path.isabs(exe) and not exe.lower().startswith(sysroot):
            dirs.append(os.path.dirname(exe))
    except Exception:
        pass
    out, seen = [], set()
    for d in dirs:
        d = os.path.expandvars((d or "").strip().strip('"')).rstrip("\\/")
        if d and d.lower() not in seen and os.path.isdir(d):
            seen.add(d.lower())
            out.append(d)
    return out


def _scan_msi_folders(full, words, cap):
    """MSI 安装目录索引：值名即目录路径，
    命中程序名且目录仍在 → MSI 卸载残留。返回目录路径列表（并入文件项）。"""
    out = []
    sub = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Installer\Folders"
    for flag in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub, 0,
                                winreg.KEY_READ | flag) as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    try:
                        vn, _vd, _t = winreg.EnumValue(k, i)
                    except OSError:
                        continue
                    d = (vn or "").rstrip("\\")
                    base = os.path.basename(d)
                    if base and _res_hit(base, full, words) and os.path.isdir(d):
                        out.append(d)
                        if len(out) >= cap:
                            return out
        except OSError:
            continue
    return out






def _reg_del_ok(entry):
    """该项是否在可删除范围内（返回 (ok, 是否删值)）。"""
    if entry.get("hive") not in ("HKLM", "HKCU"):
        return False, False
    path = (entry.get("path") or "").strip()
    tag = entry.get("tag") or ""
    # 卸载前已有：按通用规则试（这类项本来是扫描产物，形态与上面一致）
    rules = [r for r in _REG_DEL_RULES if r[0] == tag] or list(_REG_DEL_RULES)
    for _t, pat, is_value in rules:
        if re.match(pat, path, re.I):
            if is_value and not (entry.get("value") or "").strip():
                continue          # 启动项没有值名 → 不知道删什么，拒绝
            return True, is_value
    return False, False













def _installed_index():
    """已安装应用的「可识别名字」集合 → 用来判断某个目录还有没有主。"""
    names = set()
    if winreg is None:
        return names
    for hive, root in _UNINST_ROOTS:
        hkey = _HIVE_KEYS.get(hive)
        if hkey is None:
            continue
        try:
            with winreg.OpenKey(hkey, root, 0, winreg.KEY_READ) as k:
                n = winreg.QueryInfoKey(k)[0]
                subs = []
                for i in range(min(n, 4000)):
                    try:
                        subs.append(winreg.EnumKey(k, i))
                    except OSError:
                        break
        except OSError:
            continue
        for sub in subs:
            full = root + "\\" + sub
            vals = {}
            for nm, _t, data in _reg_values(hive, full, cap=200):
                vals[str(nm).lower()] = data
            disp = str(vals.get("displayname") or "").strip()
            if not disp:
                continue                  # 没名字的卸载项（补丁/组件）→ 不进索引
            nm = _norm_name(disp)
            if nm:
                names.add(nm)
            # ⚠️ 光比 DisplayName 不够：AppData 下的目录名常是**厂商名**或
            #    内部代号（`Netease` / `Logishrd`），跟「网易云音乐」「罗技 G HUB」
            #    对不上 → 全被判成孤儿（实测误报 455 项）。所以把发行商和
            #    InstallLocation 的**每一段路径**都当别名收进索引。
            pub = str(vals.get("publisher") or "").strip()
            if pub:
                pn = _norm_name(pub)
                if len(pn) >= 4:          # 太短的（AMD 这类）交给 KEEP 名单
                    names.add(pn)
            loc = str(vals.get("installlocation") or "").strip()
            if loc:
                for seg in re.split(r"[\\/]+", loc):
                    sn = _norm_name(seg)
                    if len(sn) >= 3 and sn not in ("program files", "program files x86",
                                                   "programdata", "c", "d", "e"):
                        names.add(sn)
    return names


def _has_owner(dirname, names):
    """这个目录名能否对上某个已安装应用。

    ⚠️ 判断刻意偏宽松（包含关系就算「有主」）——**宁可漏报也不误报**：
    把别人正在用的目录当残留报出来，比少报几个严重得多。
    """
    d = _norm_name(dirname)
    if not d or len(d) < 3:
        return True                       # "bin" / "x86" 这类短名 → 不判残留
    for nm in names:
        if len(nm) < 3:
            continue
        if d in nm or nm in d:
            return True
    return False


def _leftover_confidence(path):
    """按目录内容给置信度（借鉴成熟卸载工具的 ConfidenceLevel 分级思路，不抄代码）。
    """
    try:
        ents = []
        with os.scandir(path) as it:
            for e in it:
                ents.append(e)
                if len(ents) > 200:
                    break
    except OSError:
        return "low", 0, 0
    n = len(ents)
    size = dir_size(path, cap=3000)[0]
    if n == 0:
        return "high", 0, size
    noise = (".log", ".tmp", ".temp", ".cache", ".dat", ".ini", ".db", ".dmp",
             ".old", ".bak", ".wer", ".etl")
    small = all(e.is_file() and e.name.lower().endswith(noise) for e in ents)
    if small and size < 5 * 1024 * 1024:
        return "mid", n, size
    return "low", n, size








# 这些目录本身及其上层绝不允许作为「残留」被整个删掉
_PROTECTED_ROOTS = (
    "c:\\windows", "c:\\program files", "c:\\program files (x86)",
    "c:\\programdata", "c:\\users",
)


def _path_is_protected(path):
    """是不是受保护目录（系统目录本身、或盘符根）→ 一律拒绝删除。"""
    try:
        p = os.path.normcase(os.path.normpath(os.path.abspath(path)))
    except Exception:                                        # noqa: BLE001
        return True
    if len(p) <= 3:                                          # "c:\\" 这种盘根
        return True
    for r in _PROTECTED_ROOTS:
        if p == r:
            return True
    # 在某个在用程序的安装目录里（含等于）→ 也拒绝
    for d in _IN_USE_CACHE["dirs"] or ():
        if p == d:
            return True
    return False






_IM_REG_ROOTS = (("HKLM", r"SOFTWARE"), ("HKCU", r"SOFTWARE"))

_MONITOR = {"active": False, "since": 0.0, "started": "", "user_data": False,
            "roots": [], "files": {}, "dirs": {}, "reg_top": {}}






def _im_hive(label):
    if winreg is None:
        return None
    return (winreg.HKEY_LOCAL_MACHINE if label == "HKLM"
            else winreg.HKEY_CURRENT_USER if label == "HKCU" else None)


def install_monitor_roots(user_data=False):
    """监视范围：默认只盯「安装会碰的位置」。
    """
    out = []
    for k in ("ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        p = os.environ.get(k)
        if p and os.path.isdir(p):
            out.append(p)
    up = os.environ.get("USERPROFILE") or ""
    lad = os.environ.get("LOCALAPPDATA") or ""
    rad = os.environ.get("APPDATA") or ""
    for p in (os.path.join(up, "Desktop"),
              os.path.join(os.environ.get("PUBLIC") or r"C:\Users\Public", "Desktop"),
              os.path.join(rad, r"Microsoft\Windows\Start Menu\Programs"),
              os.path.join(lad, "Programs"),
              os.path.join(lad, r"Microsoft\Windows\Start Menu\Programs")):
        if p and os.path.isdir(p):
            out.append(p)
    if user_data:
        for p in (lad, rad):
            if p and os.path.isdir(p):
                out.append(p)
    # 短的先入，长的若落在已选根之下就跳过（否则同一批文件会被扫两遍）
    out.sort(key=len)
    res, seen = [], []
    for p in out:
        np = os.path.normcase(os.path.abspath(p))
        if np in seen or any(np.startswith(q + os.sep) for q in seen):
            continue
        seen.append(np)
        res.append(p)
    return res


def _im_snapshot(roots, cap=600000):
    """扫文件系统 → ({normcase: (mtime, 原路径)}, {normcase: 原路径})。

    键用 normcase 是必须的：Windows 路径大小写不敏感，不统一会把同一个文件
    当成两个、新增/删除判断全错。原路径一起存是为了报告时能显示（normcase
    会把整条路径变小写）。
    """
    files, dirs = {}, {}
    for base in roots:
        stack = [base]
        while stack and len(files) <= cap:
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                dirs[os.path.normcase(e.path)] = e.path
                                stack.append(e.path)
                            elif e.is_file(follow_symlinks=False):
                                files[os.path.normcase(e.path)] = (e.stat().st_mtime,
                                                                   e.path)
                        except OSError:
                            pass
            except OSError:
                pass
    return files, dirs


def _im_top_baseline():
    """注册表浅层基线：HKLM/HKCU 下 SOFTWARE 的直接子键名。
    """
    out = {}
    for label, sub in _IM_REG_ROOTS:
        root = _im_hive(label)
        names = set()
        if root is not None:
            try:
                with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            names.add(winreg.EnumKey(k, i))
                        except OSError:
                            pass
            except OSError:
                pass
        out[label] = names
    return out


def _im_scan_reg(since_ft, skip=(), cap=1500):
    """剪枝扫描注册表改动：LastWriteTime 早于起点 → 整棵子树跳过。
    """
    out = []
    if winreg is None:
        return out
    skip = tuple(s for s in (skip or ()) if s)
    for label, sub in _IM_REG_ROOTS:
        root = _im_hive(label)
        if root is None:
            continue
        stack = [sub]
        while stack and len(out) < cap:
            s = stack.pop()
            if any(s == p or s.startswith(p + "\\") for p in skip):
                continue                  # 整棵新建的子树已单独报过
            try:
                with winreg.OpenKey(root, s, 0, winreg.KEY_READ) as k:
                    nk, nv, mt = winreg.QueryInfoKey(k)
                    if not mt or mt <= since_ft:
                        continue
                    out.append({"hive": label, "path": s, "keys": nk, "vals": nv,
                                "when": _unix_from_ft(mt)})
                    for i in range(nk):
                        try:
                            stack.append(s + "\\" + winreg.EnumKey(k, i))
                        except OSError:
                            pass
            except OSError:
                pass
    return out


def _im_new_top_keys(base):
    """对比浅层基线 → 监视期间新建的厂商根（可整棵删）。"""
    out = []
    for label, names in _im_top_baseline().items():
        for nm in sorted(names - set((base or {}).get(label) or ())):
            out.append({"hive": label, "path": r"SOFTWARE\%s" % nm})
    return out


def install_monitor_start(user_data=False):
    """开始监视：记时间戳 + 建基线（文件约 4 秒，注册表瞬时）。"""
    roots = install_monitor_roots(user_data)
    if not roots:
        return {"ok": False, "msg": "没有可监视的目录"}
    t0 = time.time()
    files, dirs = _im_snapshot(roots)
    _MONITOR.update({
        "active": True, "since": t0,
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "user_data": bool(user_data), "roots": roots,
        "files": files, "dirs": dirs, "reg_top": _im_top_baseline()})
    return {"ok": True, "files": len(files), "dirs": len(dirs),
            "secs": round(time.time() - t0, 1), "roots": roots}


def install_monitor_status():
    if not _MONITOR.get("active"):
        return {"active": False, "files": 0, "elapsed": 0, "roots": []}
    return {"active": True, "started": _MONITOR.get("started") or "",
            "elapsed": int(time.time() - (_MONITOR.get("since") or 0)),
            "files": len(_MONITOR.get("files") or {}),
            "roots": list(_MONITOR.get("roots") or []),
            "user_data": bool(_MONITOR.get("user_data"))}


def install_monitor_cancel():
    """放弃本次监视（不扫描、不报告）。"""
    was = bool(_MONITOR.get("active"))
    _MONITOR.update({"active": False, "files": {}, "dirs": {}, "reg_top": {}})
    return {"ok": was, "msg": "已放弃监视" if was else "当前没有进行中的监视"}


def _im_under(p, ns):
    """p 的任一祖先目录在 ns（normcase 集合）里。"""
    par = os.path.dirname(p)
    while len(par) > 3:
        if os.path.normcase(par) in ns:
            return True
        par = os.path.dirname(par)
    return False


def install_monitor_stop(cap=3000):
    """停止监视 → 「这次安装动了什么」。"""
    st = dict(_MONITOR)
    if not st.get("active"):
        return {"ok": False, "msg": "当前没有正在进行的监视"}
    _MONITOR.update({"active": False, "files": {}, "dirs": {}, "reg_top": {}})
    t0, since = time.time(), st["since"]
    old_f, old_d = st.get("files") or {}, st.get("dirs") or {}
    roots = st.get("roots") or install_monitor_roots(st.get("user_data"))

    new_f, new_d = _im_snapshot(roots)
    created, modified, deleted = [], [], []
    for np, (mt, op) in new_f.items():
        o = old_f.get(np)
        if o is None:
            created.append((op, mt))
        elif mt - o[0] > 0.5:
            modified.append(op)
    for np, (_mt, op) in old_f.items():
        if np not in new_f:
            deleted.append(op)

    # 新增目录只留最上层：子目录一起列是噪音（删父时子跟着没）
    nd = [op for np, op in new_d.items() if np not in old_d]
    nd_ns = {os.path.normcase(p) for p in nd}
    files_out = [{"path": p, "kind": "dir", "bytes": 0,
                  "tag": "新增目录", "deletable": True}
                 for p in nd if os.path.normcase(os.path.dirname(p)) not in nd_ns]
    in_dir = 0
    for p, _mt in created:
        if _im_under(p, nd_ns):
            in_dir += 1                   # 已被上层新增目录涵盖，不重复列
            continue
        try:
            sz = os.path.getsize(p)
        except OSError:
            sz = 0
        files_out.append({"path": p, "kind": "file", "bytes": sz,
                          "tag": "新增文件", "deletable": True})
    # 被覆盖的文件只报告不删除 —— 删掉会弄坏原来的程序
    for p in modified[:cap]:
        files_out.append({"path": p, "kind": "file", "bytes": 0,
                          "tag": "被覆盖", "deletable": False})

    new_top = _im_new_top_keys(st.get("reg_top"))
    reg_hit = _im_scan_reg(_ft_from_unix(since),
                           skip=[k["path"] for k in new_top], cap=1500)
    # 剪枝是按「子键被写过 → 父键时间戳也更新」冒泡的，所以 `SOFTWARE` 这种
    # 顶层容器必然命中却毫无信息量（它自己没被写，只是记录了下属变化）。
    reg_hit = [k for k in reg_hit
               if k["path"].upper() not in ("SOFTWARE", r"SOFTWARE\WOW6432NODE")]
    reg_out = []
    for k in new_top:
        # 也过一遍删除规则（防御性）：万一将来扫描逻辑带出可删范围外的路径，
        # 这里会自动降级成「只报告」而不是让清理端拒绝。
        ok_del, is_val = _reg_del_ok({"hive": k["hive"], "path": k["path"]})
        reg_out.append({"hive": k["hive"], "path": k["path"], "value": "",
                        "tag": "新建键", "deletable": bool(ok_del and not is_val),
                        "why": "这次安装新建的厂商根（可整棵删除）"})
    for k in reg_hit:
        # ⚠️ 「被写入」**一律不可删**，哪怕路径落在可删除规则内。
        # 原因：它是**覆盖既有键**（原有程序还在用它），删掉会弄坏原来的程序；
        # 而且监视期间别的程序也在写（实测捞到搜狗输入法的键），
        # 那些根本不是这次安装带来的。只有「新建键」才是本次新增、可安全删除。
        reg_out.append({"hive": k["hive"], "path": k["path"], "value": "",
                        "tag": "被写入", "deletable": False,
                        "why": "监视期间被写入（可能是别的程序在写、也可能覆盖了"
                               "原有配置）—— 只报告，不清理"})
    return {"ok": True, "secs": int(time.time() - since),
            "scan_secs": round(time.time() - t0, 1),
            "files": files_out[:cap], "reg": reg_out[:cap],
            "deleted": deleted[:200],
            "n_created": len(created), "n_in_dir": in_dir,
            "n_new_dirs": len(nd),
            "n_modified": len(modified), "n_deleted": len(deleted),
            "n_new_top": len(new_top), "n_reg_hit": len(reg_hit),
            "truncated": len(files_out) > cap or len(reg_out) > cap}


# 目录名"像系统本体"的前缀：windows* / microsoft* 一律不碰
_IMMUNE_PREFIXES = ("windows", "microsoft", "system32", "syswow64", "$", ".")
















def _recycle_bin_items(root):
    """某个卷的回收站里现有多少项。查不到返回 -1。"""
    if os.name != "nt":
        return -1
    try:
        info = _SHQUERYRBINFO()
        info.cbSize = ctypes.sizeof(_SHQUERYRBINFO)
        fn = ctypes.windll.shell32.SHQueryRecycleBinW
        fn.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(_SHQUERYRBINFO)]
        fn.restype = ctypes.c_long
        if fn(root, ctypes.byref(info)) != 0:
            return -1
        return int(info.i64NumItems)
    except Exception:
        return -1


def _files_in_use(paths, limit=300):
    """探测这些路径里哪些正被占用（拿不到独占句柄）。

    删除前先探一次：被占用的直接跳过并说明「关掉相关程序再试」，
    比让 os.remove 抛 WinError 32 报一句「拒绝访问」清楚得多。
    """
    inuse = set()
    if os.name != "nt":
        return inuse
    try:
        import ctypes as _ct
        _k32 = _ct.windll.kernel32
        _GENERIC_READ = 0x80000000
        _OPEN_EXISTING = 3
        _BACKUP_SEMANTICS = 0x02000000      # 目录必须带这个才打得开
        _INVALID = _ct.c_void_p(-1).value
        for p in list(paths or [])[:limit]:
            if not p:
                continue
            try:
                if not os.path.exists(p):
                    continue
                _isdir = os.path.isdir(p)
                # ⚠️ 目录**不会被进程「占用」**（没有排他目录句柄这回事）。用
                # CreateFileW(dwShareMode=0) 去探目录，会把「权限不足 / 系统句柄」
                # 误判成「正被程序占用」—— 用户反馈：SiNew 目录后台根本没程序，
                # 清理却失败说「文件被使用」。目录直接跳过探测，删除失败时再由
                # _recycle_one/_hard_delete 报真实原因（权限不足 / 非空）。
                if _isdir:
                    continue
                _h = _k32.CreateFileW(
                    _ct.c_wchar_p(p), _GENERIC_READ,
                    0,                          # 不共享 → 能打开才算没被占用
                    None, _OPEN_EXISTING,
                    _BACKUP_SEMANTICS if _isdir else 0, None)
                if _h == _INVALID or (_h & 0xFFFFFFFFFFFFFFFF) == 0xFFFFFFFFFFFFFFFF:
                    inuse.add(p)
                else:
                    _k32.CloseHandle(_h)
            except Exception:                   # noqa: BLE001
                continue
    except Exception:                           # noqa: BLE001
        return inuse
    return inuse


def _hard_delete(path):
    """永久删除文件/目录（不进回收站）。

    只应该在用户**明确关掉「删除前备份」**时使用。默认路径永远走
    （可还原）—— 这是本项目的既有铁律：删除动作先留退路。
    """
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            import shutil as _sh
            _sh.rmtree(path)
        else:
            os.remove(path)
        return True, ""
    except OSError as e:
        return False, str(e)[:120]
    except Exception as e:                                  # noqa: BLE001
        return False, str(e)[:120]


def _recycle_one(path):
    """把一个文件/目录送进回收站。返回 (结果, 说明)。
    ⚠️ **判定不看返回码**：实测 rc 会给出假阴性（返回 2，但文件其实已经好好
    躺在回收站里了）。这里用「文件是否还在 + 回收站项目数有没有 +1」两个事实
    来判断，避免把「已移入回收站」误报成「删除失败」，也避免把「永久删除」
    谎报成「可还原」。

    """
    if os.name != "nt":
        return "failed", "非 Windows 环境"
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    if drive and not os.path.isdir(drive + "\\$Recycle.Bin"):
        return "nobin", "该磁盘没有回收站"
    root = (drive + "\\") if drive else None
    before = _recycle_bin_items(root)
    try:
        buf = ctypes.create_unicode_buffer(os.path.abspath(path) + "\0")
        op = _SHFILEOPSTRUCTW()
        op.wFunc = _FO_DELETE
        op.pFrom = ctypes.cast(buf, ctypes.c_wchar_p)
        op.fFlags = (_FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_NOERRORUI
                     | _FOF_SILENT)
        fn = ctypes.windll.shell32.SHFileOperationW
        fn.argtypes = [ctypes.POINTER(_SHFILEOPSTRUCTW)]
        fn.restype = ctypes.c_int
        rc = fn(ctypes.byref(op))
    except Exception as e:
        return "failed", "回收站调用失败（%s）" % str(e)[:40]
    if os.path.exists(path):
        return "failed", "删除未生效（码 %d）" % rc
    if _recycle_bin_items(root) > before >= 0:
        return "recycled", ""
    if rc == 0 and not op.fAnyOperationsAborted:
        return "recycled", ""
    return "gone", "该卷回收站不可用，已永久删除"




def _recycle_many(paths):
    """把一批文件/目录**一次调用**送进回收站。返回 (成功数, 失败数)。
    """
    if os.name != "nt":
        return 0, len(paths or ())
    groups = {}
    for p in (paths or ()):
        try:
            ap = os.path.abspath(str(p))
        except Exception:
            continue
        if not os.path.exists(ap):
            continue
        drive = os.path.splitdrive(ap)[0]
        groups.setdefault(drive, []).append(ap)
    ok = bad = 0
    for drive, items in groups.items():
        # 回收站不可用的卷：交给调用方按"永久删除"计数
        if drive and not os.path.isdir(drive + "\\$Recycle.Bin"):
            bad += len(items)
            continue
        # 一次最多 2000 条，避免超长路径列表（实测这个量级没问题）
        for i in range(0, len(items), 2000):
            chunk = items[i:i + 2000]
            try:
                blob = "\0".join(chunk) + "\0\0"
                buf = ctypes.create_unicode_buffer(blob)
                op = _SHFILEOPSTRUCTW()
                op.wFunc = _FO_DELETE
                op.pFrom = ctypes.cast(buf, ctypes.c_wchar_p)
                op.fFlags = (_FOF_ALLOWUNDO | _FOF_NOCONFIRMATION
                             | _FOF_NOERRORUI | _FOF_SILENT)
                fn = ctypes.windll.shell32.SHFileOperationW
                fn.argtypes = [ctypes.POINTER(_SHFILEOPSTRUCTW)]
                fn.restype = ctypes.c_int
                fn(ctypes.byref(op))
            except Exception:
                pass
            for p in chunk:                       # 以"文件是否还在"为准
                if os.path.exists(p):
                    bad += 1
                else:
                    ok += 1
    return ok, bad


















def _entry_gone_exe(it):
    """一个 ARP 条目是否「已失效」—— 返回那个已不存在的卸载程序路径，否则 ""。
    """
    cmd = (it.get("uninstall") or it.get("quiet") or "").strip()
    if not cmd or "msiexec" in cmd.lower():
        return ""
    exe, _a = parse_uninstall_cmd(cmd)
    if not exe or not os.path.isabs(exe) or os.path.exists(exe):
        return ""
    return exe


def _orphan_dir_evidence(inst):
    """正向证据链：残留目录 =「已失效安装记录」指向、且仍然存在的目录。
      新：只认有证据的目录 —— 必须存在一条失效记录，且它记录的安装位置 /
          卸载程序目录 / 图标目录正好落在这个目录上，**正向证据**。也就是
          卸载后复查残留、检查孤立安装目录的做法：
          先确定「这是谁的」，再谈要不要删。
    代价是检出数量下降（宁可漏报），这正是安全该有的方向。

    """
    ev = {}
    for it in inst or []:
        gone = _entry_gone_exe(it)
        if not gone:
            continue
        name = it.get("name") or ""
        cands = []
        loc = str(it.get("location") or "").strip()
        if loc and os.path.isabs(loc):
            cands.append((loc, "原安装位置"))
        cands.append((os.path.dirname(gone), "卸载程序所在目录"))
        icon = str(it.get("icon") or "").split(",")[0].strip().strip('"')
        if icon and os.path.isabs(icon):
            cands.append((os.path.dirname(icon), "图标所在目录"))
        for raw, why in cands:
            np = _norm_path(raw)
            if not np or np in ev or not os.path.isdir(raw):
                continue
            if _is_protected_dir(raw):
                continue                      # 系统 / 容器目录直接不要
            # ⚠️ 两个「还在用」的硬判据（用户当场指出 `WorkDaddy` 101 MB 被误报）：
            #   ① 有进程在跑 → 肯定在用，绝不是残留；
            #   ② 目录里有**主程序 exe**（非卸载程序）→ 只是卸载器丢了或改了名，
            #      程序本体还在。Inno Setup 常把 `unins000.exe` 改名成
            #      「卸载 XXX.exe」，而 `_entry_gone_exe` 只认原路径 → 整目录
            #      被误判成残留，这是本次误报的主因。
            if _dir_in_use(raw):
                continue
            if _dir_has_program_exe(raw):
                continue
            ev[np] = {"path": os.path.abspath(raw), "src": name,
                      "why": why, "missing": gone}
    return ev




def _proc_image_dirs(max_age=15.0):
    """正在运行的进程的可执行文件所在目录（规范化小写集合）。
    为什么必须要这个判据：装着的软件**不一定有 InstallLocation**（绿色版/
    自解压/商店外安装），ARP 里也可能没登记 —— 但它**正跑着**，那目录显然
    不能算残留。实测用户当场指出「`%LOCALAPPDATA%\\Programs\\WorkDaddy`
    （101 MB）正在用却被报成残留」。

    """
    now = time.time()
    if now - _PROC_DIR_CACHE["ts"] < max_age:
        return _PROC_DIR_CACHE["v"]
    dirs = set()
    script = ("Get-Process | ForEach-Object { try { $_.Path } catch {} } | "
              "Where-Object { $_ }")
    rc, out = ps(script, timeout=60)
    for line in (out or "").splitlines():
        p = line.strip().strip('"')
        if not p or not os.path.isabs(p):
            continue
        d = os.path.dirname(p)
        for _ in range(2):
            if not d or len(d) <= 3:
                break
            nd = _norm_path(d)
            if nd:
                dirs.add(nd)
            d = os.path.dirname(d)
    _PROC_DIR_CACHE["ts"] = now
    _PROC_DIR_CACHE["v"] = dirs
    return dirs


def _dir_in_use(path):
    """这个目录（或它下面）是否有正在运行的程序。"""
    np = _norm_path(path)
    if not np:
        return False
    pre = np.rstrip("\\/") + os.sep.lower()
    for d in _proc_image_dirs():
        if d == np or d.startswith(pre):
            return True
    return False


def _dir_has_program_exe(path, depth=2):
    """目录里有没有「不是卸载程序」的 .exe → 程序本体大概率还在。
    """
    try:
        for e in os.scandir(path):
            if e.is_file() and e.name.lower().endswith(".exe"):
                nm = e.name.lower()
                if nm.startswith(("unins", "uninst", "卸载")) or "uninstall" in nm:
                    continue                     # 卸载程序本身不算证据
                return e.name
            if e.is_dir() and depth > 1:
                try:
                    for e2 in os.scandir(e.path):
                        if e2.is_file() and e2.name.lower().endswith(".exe"):
                            nm = e2.name.lower()
                            if nm.startswith(("unins", "uninst", "卸载")) or "uninstall" in nm:
                                continue
                            return e2.name
                except OSError:
                    pass
    except OSError:
        pass
    return ""


def orphan_index():
    """已装程序索引。
    """
    claimed, toks = set(), set()
    inst = list_software()
    for it in inst:
        for src in (it.get("name"), it.get("publisher")):
            full, _w = _res_tokens(src or "", "")
            toks |= full
        # 已失效的记录不能「认领」目录 —— 否则它自己的残留目录会被自己挡住，
        # 证据链刚找到就又被排除掉（两个方向必须一致）。
        if _entry_gone_exe(it):
            continue
        loc = _norm_path(it.get("location"))
        if loc:
            claimed.add(loc)
        icon = (it.get("icon") or "").split(",")[0].strip().strip('"')
        if icon:
            d = _norm_path(os.path.dirname(icon))
            if d:
                claimed.add(d)
        for cmd in (it.get("uninstall"), it.get("quiet")):
            exe, _a = parse_uninstall_cmd(cmd or "")
            if exe and os.path.isabs(exe):
                d = _norm_path(os.path.dirname(exe))
                if d:
                    claimed.add(d)
    claimed |= _msi_folder_dirs()
    claimed |= _svc_image_dirs()
    claimed |= _startup_dirs()
    return claimed, toks, inst


def _orphan_entries(inst, cap):
    """A. 孤儿卸载项：卸载程序文件已不存在（MSI 条目由系统维护，跳过）。"""
    out = []
    for it in inst:
        cmd = it.get("uninstall") or it.get("quiet") or ""
        key = it.get("key") or ""
        if not cmd or "msiexec" in cmd.lower():
            continue
        exe, _a = parse_uninstall_cmd(cmd)
        if not exe or not os.path.isabs(exe) or os.path.exists(exe):
            continue
        hive, _, rest = key.partition("\\")
        out.append({"hive": hive, "path": rest, "tag": "孤儿卸载项",
                    "value": it.get("name") or "", "missing": exe})
        if len(out) >= cap:
            break
    return out


def _svc_exe(img):
    """服务 ImagePath → 可执行文件绝对路径。
    """
    s = str(img or "").strip()
    if not s:
        return ""
    m = re.match(r'^"([^"]+)"', s)           # "C:\...\x.exe" -k
    if m:
        s = m.group(1)
    else:
        s = s.split(" ")[0] if " " in s else s
    s = s.strip('"')
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    s = re.sub(r"^\\\?\?\\", "", s)          # \??\C:\... → C:\...
    low = s.lower()
    if low.startswith("\\systemroot\\"):     # \SystemRoot\System32\... → C:\Windows
        s = os.path.join(sysroot, s[len("\\systemroot\\"):])
    elif low.startswith("system32\\"):
        s = os.path.join(sysroot, s)
    s = os.path.expandvars(s)
    if not re.search(r"\.(?:exe|sys|dll)$", s, re.I):
        return ""
    return s


def _svc_image_dirs():
    """所有服务的 ImagePath 所在目录（有服务的程序目录不该被当成残留目录）。"""
    dirs = set()
    if winreg is None:
        return dirs
    base = r"SYSTEM\CurrentControlSet\Services"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base, 0, winreg.KEY_READ) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    sn = winreg.EnumKey(k, i)
                    with winreg.OpenKey(k, sn) as sk:
                        img = str(winreg.QueryValueEx(sk, "ImagePath")[0])
                except OSError:
                    continue
                exe = _svc_exe(img)
                if exe and os.path.isabs(exe):
                    d = _norm_path(os.path.dirname(exe))
                    if d:
                        dirs.add(d)
    except OSError:
        pass
    return dirs


def _startup_dirs():
    """启动项指向的目录（有自启动的程序目录不该被当成残留目录）。"""
    dirs = set()
    if winreg is None:
        return dirs
    for hive, sub in STARTUP_LOCATIONS:
        root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    try:
                        _vn, vd, _t = winreg.EnumValue(k, i)
                    except OSError:
                        continue
                    exe, _a = parse_uninstall_cmd(str(vd))
                    if exe and os.path.isabs(exe):
                        d = _norm_path(os.path.dirname(exe))
                        if d:
                            dirs.add(d)
        except OSError:
            continue
    return dirs


def _msi_folder_dirs():
    """MSI 安装目录索引（`Installer\\Folders` 的值名即目录路径）——
    MSI 装的程序大多不写 InstallLocation，靠这个索引认领它们的目录。"""
    dirs = set()
    if winreg is None:
        return dirs
    sub = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Installer\Folders"
    for flag in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub, 0,
                                winreg.KEY_READ | flag) as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    try:
                        vn, _vd, _t = winreg.EnumValue(k, i)
                    except OSError:
                        continue
                    d = _norm_path(vn)
                    if d:
                        dirs.add(d)
        except OSError:
            continue
    return dirs


def _orphan_startup(cap):
    """B. 孤儿启动项：Run/RunOnce 的值指向不存在的可执行文件。"""
    out = []
    if winreg is None:
        return out
    for hive, sub in STARTUP_LOCATIONS:
        root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    try:
                        vn, vd, _t = winreg.EnumValue(k, i)
                    except OSError:
                        continue
                    if _exe_from_path(vd):          # 目标还在
                        continue
                    exe, _a = parse_uninstall_cmd(str(vd))
                    if not exe or not os.path.isabs(exe) or os.path.exists(exe):
                        continue                    # 系统命令 / 相对路径，不动
                    out.append({"hive": hive, "path": sub, "value": vn,
                                "tag": "孤儿启动项"})
                    if len(out) >= cap:
                        return out
        except OSError:
            continue
    return out


def _orphan_services(cap):
    """B. 孤儿服务：ImagePath 指向的可执行文件已不存在。"""
    out = []
    base = r"SYSTEM\CurrentControlSet\Services"
    if winreg is None:
        return out
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base, 0, winreg.KEY_READ) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    sn = winreg.EnumKey(k, i)
                except OSError:
                    continue
                if sn.lower() in _SKIP_ENTRIES:
                    continue
                try:
                    with winreg.OpenKey(k, sn) as sk:
                        try:
                            img = str(winreg.QueryValueEx(sk, "ImagePath")[0])
                        except OSError:
                            continue
                except OSError:
                    continue
                exe = _svc_exe(img)
                if not exe or not os.path.isabs(exe) or os.path.exists(exe):
                    continue
                out.append({"hive": "HKLM", "path": base + "\\" + sn,
                            "tag": "孤儿服务", "value": exe})
                if len(out) >= cap:
                    break
    except OSError:
        pass
    return out


def _orphan_dirs(claimed, toks, cap, inst=None):
    """D. 残留目录 —— 走正向证据链，而不是「无人认领」。
    """
    ev = _orphan_dir_evidence(list_software() if inst is None else list(inst))
    claimed = claimed or set()
    out = []
    for np, info in ev.items():
        if len(out) >= min(cap, 45):
            break
        p = info["path"]
        # 只按「整目录被认领」排除（活着的程序的安装位置正好是它）。
        # 不复用旧的「父目录被认领就跳过」：claimed 里含 %TEMP%、MSI 索引这类
        # 宽泛容器，父级前缀匹配会把证据链刚找到的目录整片吞掉（实测如此）。
        if np in claimed:
            continue
        if not os.path.isdir(p) or _is_protected_dir(p):
            continue
        try:
            sz = dir_size(p, cap=600)[0]
        except Exception:
            sz = 0
        out.append({"path": p, "kind": "dir", "bytes": sz,
                    "tag": "残留目录·%s" % info["why"], "weak": True,
                    "evidence": "程序「%s」的%s；卸载程序已不存在：%s"
                                % (info["src"], info["why"], info["missing"])})
    out.sort(key=lambda x: -x["bytes"])
    return out[:min(cap, 45)]





def _dir_has_any_file(path, cap=500):
    """目录（含子树）里是否存在任何文件。读不到 → 当作有文件（保守，不误报）。"""
    n = 0
    try:
        for _dp, _dn, fn in os.walk(path):
            if fn:
                return True
            n += 1
            if n > cap:
                return True                # 目录极深，避免拖死
    except OSError:
        return True
    return False


def _leftover_empty_dirs(claimed=None, cap=40, max_depth=2, toks=None):
    """空目录残留 —— 安装根下「整棵子树不含任何文件」的目录。

    **为什么必须单独有这一条**：`_orphan_dir_evidence` 要求「存在一条**已失效的
    ARP 记录**指向这个目录」。但程序被**完全卸载**时，ARP 记录会一起消失 ——
    此时留下的空文件夹**没有任何证据链可依**，于是永远不显示。
    而「卸载完只留一个空文件夹」恰恰是最常见的情形（本机实测：350 条 ARP 里
    只有 1 个目录能被证据链捕获）。

    对应的做法是「搜索词 × 搜索路径」直接找，
    不依赖安装记录。这里取一个**更保守**的版本：只报**完全不含文件**的目录 ——
    删掉它不可能丢任何数据，所以即使没有证据也安全。另外必须：
      · 不属于任何在装程序（claimed / 装程序名下的目录）；
      · 不是受保护目录（`_is_protected_dir`）；
      · 名字不像系统目录（走 _SKIP_ENTRIES）。
    结果标 weak=True（低置信、默认不勾选），由用户逐项确认。

    `toks`（在装程序名/发布者的特征词，取自 `orphan_index()`）非空时，
    路径里**任意一段**命中就跳过：那段说明这个空目录属于**仍在装**的厂商
    （`ProgramData` 下的 `ASUS\\Virtual Pet`、`Local` 下的 `Tencent\\QQ` 这种），
    有主 ≠ 孤儿。本机实测这一步把 147 条降到 120 条，砍掉的全是同类噪音。
    """
    claimed = {os.path.normcase(str(c)) for c in (claimed or ())}
    toks = set(toks or ())
    out = []
    # 内部多收一些再排序：只按根目录顺序取前 cap 个会让 `%ProgramFiles%` 把
    # 名额占满，`%LOCALAPPDATA%\Programs\<产品>`（最常见的空残留）反而看不到。
    pool = max(int(cap), 400)
    stop = False
    for env in _LEFTOVER_ROOTS:
        if stop:
            break
        base = os.environ.get(env) or ""
        if not base or not os.path.isdir(base):
            continue
        stack = [(base, 0)]
        base_len = len(os.path.normpath(base)) + 1
        while stack:
            if len(out) >= pool:
                stop = True
                break
            cur, depth = stack.pop()
            try:
                entries = list(os.scandir(cur))
            except (OSError, PermissionError):
                continue
            for e in entries:
                if len(out) >= pool:          # 单个目录里的条目也要实时卡住
                    stop = True
                    break
                if not e.is_dir(follow_symlinks=False):
                    continue
                nm = e.name
                if nm.lower() in _SKIP_ENTRIES or nm.startswith("."):
                    continue
                p = e.path
                # 路径中**任意一段**命中跳过名单就跳过 —— 只查叶子名不够：
                # 这类要按中间段（microsoft / adobe）挡掉，否则系统/厂商目录会被
                # 当成"卸载残留"报出来。
                rel = os.path.normpath(p)[base_len:]
                segs = [s.lower() for s in rel.split(os.sep) if s]
                # 整段命中，或段里的**某个词**命中（`Microsoft Office` /
                # `NVIDIA Corporation` 这类要按词挡，不能只看整段）
                if any((s in _SKIP_ENTRIES or s in _LEFTOVER_EXTRA_SKIP)
                       or any(w in _SKIP_ENTRIES or w in _LEFTOVER_EXTRA_SKIP
                              for w in s.split())
                       for s in segs):
                    continue
                # 属于**仍在装**的程序 → 有主，不是孤儿残留（复用 `_res_hit`，
                # 按词匹配、不模糊，避免通用词误伤）。
                # ponytail: 厂商级判断，"厂商在装"不等于"这个子目录不是残留"
                # （如 Rockstar 在装但 GTAV 已卸载）。真需要极精确就改逐条人工确认；
                # 被跳过的空目录在「磁盘工具 → 空文件夹清理」里仍能找到。
                if toks and any(_res_hit(s, set(), toks, fuzzy=False) for s in segs):
                    continue
                np = os.path.normcase(os.path.abspath(p))
                owned = np in claimed
                # ⚠️ 受保护 ≠ 不能往里看。`%LOCALAPPDATA%\Programs`、`C:\Program Files`
                # 都在免疫名单里（**删除**时必须挡住），但它们的**子目录**才是残留
                # 目录真正所在（`%LOCALAPPDATA%\Programs\<产品>`）。早先在这里直接
                # `continue`，整棵 Programs 子树都不看 —— 本机实测漏掉全部 120 个。
                # 所以：受保护目录本身永不上报，但允许在**第一层**往里下钻找空目录。
                is_prot = _is_protected_dir(p)
                if not owned and not is_prot and not _dir_has_any_file(p):
                    # 整棵子树无文件 → 空残留。**不再往下报子目录**：父目录已经空了，
                    # 子目录必然也空，一起列出来只是噪音（删父时子跟着没）。
                    try:
                        age_h = (time.time() - os.path.getmtime(p)) / 3600.0
                    except OSError:
                        age_h = 0.0
                    out.append({"path": p, "kind": "dir", "bytes": 0,
                                "tag": "空残留目录", "weak": True,
                                "age_hours": round(age_h, 1),
                                "evidence": "整个目录不含任何文件（%%%s%% 下），"
                                            "既没有在装程序认领、也没有安装记录 —— "
                                            "典型是卸载后遗留的空壳目录" % env})
                    continue
                # 有文件（或属于在装程序 / 受保护）→ 自己不能删，但**空子目录**
                # 仍可能在里面，继续下钻一层。覆盖 `%ProgramFiles%\<厂商>\<产品>`。
                if owned:
                    continue                      # 在装程序自己的目录：整棵不看
                if depth + 1 < max_depth and (not is_prot or depth == 0):
                    stack.append((p, depth + 1))
    # 越旧的越可能是残留（刚创建的可能是程序正在用），按年龄降序取前 cap 个
    out.sort(key=lambda x: -x.get("age_hours", 0))
    return out[:cap]


def _broken_shortcuts(cap):
    """C. 失效快捷方式：桌面 / 开始菜单里指向不存在目标的 .lnk。"""
    out = []
    up = os.environ.get("USERPROFILE") or ""
    pub = os.environ.get("PUBLIC") or r"C:\Users\Public"
    dat = os.environ.get("ProgramData") or ""
    sm = r"Microsoft\Windows\Start Menu\Programs"
    dirs = [os.path.join(up, "Desktop"), os.path.join(pub, "Desktop"),
            os.path.join(up, "AppData", "Roaming", sm), os.path.join(dat, sm)]
    dirs = [d for d in dirs if d and os.path.isdir(d)]
    if not dirs:
        return out
    script = ("$sh=New-Object -ComObject WScript.Shell;"
              "foreach($d in @(%s)){ Get-ChildItem -LiteralPath $d -Filter *.lnk "
              "-Recurse -Depth 1 -ErrorAction SilentlyContinue | ForEach-Object {"
              " $t=$sh.CreateShortcut($_.FullName).TargetPath;"
              " if($t -and -not (Test-Path -LiteralPath $t)){"
              " '{0}|||{1}' -f $_.FullName,$t } } }"
              % ",".join("'%s'" % d.replace("'", "''") for d in dirs))
    try:
        rc, o = ps(script, timeout=90)
    except Exception:
        return out
    for line in (o or "").splitlines():
        line = line.strip()
        if "|||" not in line:
            continue
        lnk, _target = line.split("|||", 1)
        lnk = lnk.strip()
        if lnk and os.path.exists(lnk):
            out.append({"path": lnk, "kind": "file", "bytes": 0,
                        "tag": "失效快捷方式"})
            if len(out) >= cap:
                break
    return out


































_ADVAPI32 = None










def set_regedit_lastkey(hive, sub):
    """把 regedit 的「上次位置」写成目标键，下次启动 regedit 会展开到那里。
    """
    if winreg is None:
        return False
    full = ("HKEY_LOCAL_MACHINE\\" if hive == "HKLM" else "HKEY_CURRENT_USER\\") + sub
    key = r"Software\Microsoft\Windows\CurrentVersion\Applets\Regedit"
    prefix = ""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            cur, _t = winreg.QueryValueEx(k, "LastKey")
            if isinstance(cur, str) and "\\" in cur:
                prefix = cur.split("\\", 1)[0] + "\\"
    except OSError:
        pass
    try:
        k = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE)
    except OSError:
        return False
    try:
        winreg.SetValueEx(k, "LastKey", 0, winreg.REG_SZ, prefix + full)
    except OSError:
        return False
    finally:
        winreg.CloseKey(k)
    return True


def system_uses_dark():
    """系统「应用主题」是不是深色（True/False；读不到返回 None）。
    """
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            v, _t = winreg.QueryValueEx(k, "AppsUseLightTheme")
        return int(v) == 0
    except (OSError, ValueError, TypeError):
        return None










def reinstall_store_apps():
    """重装（重新注册）全部商店应用。
    """
    script = ("$ErrorActionPreference='SilentlyContinue';"
              "$ok=0;$fail=0;"
              "Get-AppxPackage -AllUsers | ForEach-Object {"
              "$m = Join-Path $_.InstallLocation 'AppxManifest.xml';"
              "if ($m -and (Test-Path $m)) { "
              "if (Add-AppxPackage -DisableDevelopmentMode -Register $m) { $ok++ } else { $fail++ } } };"
              "Write-Output ('RESULT,' + $ok + ',' + $fail)")
    rc, out = ps(script, timeout=1800)
    m = re.search(r"RESULT,(\d+),(\d+)", out or "")
    ok_n = int(m.group(1)) if m else 0
    fail_n = int(m.group(2)) if m else 0
    if m is None:
        return {"ok": False, "reinstalled": 0, "failed": 0,
                "msg": "重装命令没有返回结果（PowerShell 执行失败）"}
    return {"ok": True, "reinstalled": ok_n, "failed": fail_n,
            "msg": "已重新注册 %d 个商店应用%s"
                   % (ok_n, ("，%d 个失败（框架/受保护包属正常）" % fail_n) if fail_n else "")}


























def _reg_dword(key, name):
    """读一个 DWORD，读不到返回 None（不要和「值为 0」混淆）。"""
    e, _t, d = reg_read(key, name)
    if not e or d is None:
        return None
    try:
        return int(d)
    except (TypeError, ValueError):
        return None


def _reg_str(key, name):
    e, _t, d = reg_read(key, name)
    return "" if (not e or d is None) else str(d).strip()




def update_status():
    """Windows 更新是否**真的**能工作 —— 四层判定，不能只看服务。
    ⚠️ 只看 wuauserv 的 Start 值是错的（本机实测踩到）：wuauserv=2（看起来完全
    正常），但 `UX\\Settings\\PauseUpdatesExpiryTime = 2026-11-07`（未来时间）
    → 更新被**暂停**，根本收不到任何补丁，而旧实现却报「已开启」，把用户误导了。

    """
    import datetime as _dt
    start = _svc_start("wuauserv")
    svc_off = start is not None and int(start) == 4
    no_auto = _reg_dword(_UPD_AU_KEY, "NoAutoUpdate")
    no_access = _reg_dword(_UPD_POL_KEY, "DisableWindowsUpdateAccess")
    use_wsus = _reg_dword(_UPD_AU_KEY, "UseWUServer")

    # 暂停：取所有到期时间里**最晚**的那个，只要还在未来就是暂停中
    now = _dt.datetime.now(_dt.timezone.utc)
    until, paused = None, False
    for k in _PAUSE_END_KEYS:
        d = _parse_iso_utc(_reg_str(_UPD_UX_KEY, k))
        if d is None:
            continue
        if d > now:
            paused = True
        if until is None or d > until:
            until = d

    policy_off = (no_auto == 1) or (no_access == 1)
    reasons = []
    if svc_off:
        reasons.append("更新服务 wuauserv 被禁用")
    if no_auto == 1:
        reasons.append("策略 NoAutoUpdate=1 关闭了自动更新")
    if no_access == 1:
        reasons.append("策略 DisableWindowsUpdateAccess=1 关闭了所有更新功能")
    if paused:
        reasons.append("更新被暂停到 %s" % until.strftime("%Y-%m-%d"))
    if use_wsus == 1:
        reasons.append("更新由企业 WSUS 服务器接管")
    return {
        "enabled": None if start is None else not (svc_off or policy_off),
        "start": start,
        "policy_off": policy_off,
        "access_blocked": no_access == 1,
        "paused": paused,
        "paused_until": until.strftime("%Y-%m-%d") if (paused and until) else "",
        # 「暂停到 2099」= 本工具的「关闭」状态（2026-10-08 起）：
        # 服务没被禁、策略没写，只是把更新挂起很久 —— 界面要区别对待，
        # 因为恢复它只要点一下「恢复更新」，不需要重启。
        "paused_long": bool(paused and until and until.year >= 2099),
        "svc_disabled": svc_off,
        "managed": use_wsus == 1,
        "blocked": bool(svc_off or policy_off),
        "reasons": reasons,
        "aux": {n: _svc_start(n) for n, _a in _UPDATE_SVCS if n != "wuauserv"},
    }








def defender_prereq_text():
    """给 UI 用的「全关闭 Defender 需要动什么」清单（用户明确要这份说明）。"""
    svc = "\n".join("· %s（%s）—— %s" % (n, k, d)
                    for n, k, _s, d in _DEF_COMPONENTS)
    return ("全关闭 Defender 要同时处理 8 个服务/驱动 + 4 个计划任务：\n"
            + svc +
            "\n· 4 个计划任务：Cache Maintenance / Cleanup /"
            " Scheduled Scan / Verification\n\n"
            "其中两个是「前置」：\n"
            "① SecurityHealthService —— 它的服务键 ACL 只给管理员只读，"
            "直接写注册表会被拒；本工具改走 SCM（ChangeServiceConfig）绕过，"
            "不改任何 ACL。\n"
            "② WaaSMedicSvc —— 不禁它，前面做的会被 Windows 自动改回来。\n\n"
            "⚠️ 所以**事后看到它「又变回手动」不是本工具没写成** —— 更新医疗会定期"
            "把它改回去，属正常现象。判定「到底关掉没」请看实时保护 / 防病毒的"
            "实际状态，那一项不受它影响。\n\n"
            "⚠️ 普通模式下 WinDefend 有 PPL 自我保护，改完**要重启**才生效；"
            "若改不动或重启后复活，需进**安全模式**再执行一次。")






# Windows 安全中心「病毒和威胁防护 **设置**」的 URI —— 实时保护与篡改防护的
# 开关就在那一页。3 个独立来源口径一致（winhelponline / positioniseverything /
DEFENDER_SETTINGS_URI = "windowsdefender://threatsettings"
# 兜底：走「设置」App 的 Windows 安全中心入口（要多点一下，但总能到）
DEFENDER_SETTINGS_FALLBACK = "ms-settings:windowsdefender"


def open_defender_settings():
    """打开「病毒和威胁防护」设置页（实时保护 / 篡改防护 在那里）。返回 (ok, 说明)。

    ⚠️ 这些 URI 要**安全中心服务（SecurityHealthService）在跑**才有效 ——
    而本工具的「全关闭」正是把它禁掉。所以**关完之后这个链接可能打不开**
    （系统会弹「你需要新的应用来打开此链接」）。因此：
      · 有 `ms-settings:` 兜底；
      · 两个都失败时**如实告诉用户手动去哪里开**，不假装成功。
    """
    for uri in (DEFENDER_SETTINGS_URI, DEFENDER_SETTINGS_FALLBACK):
        try:
            os.startfile(uri)               # noqa: S606  Windows 专有
            return True, uri
        except OSError:
            continue
    return False, ("打不开 Windows 安全中心 —— 安全中心服务可能已被禁用。"
                   "请手动打开：开始菜单搜索「Windows 安全中心」→"
                   "「病毒和威胁防护」→「管理设置」。")


def defender_status():
    """Defender 状态 —— **实时保护 + 全关闭清单的禁用进度**。

    ⚠️ 只看「服务在不在」或只看「实时保护」都不够：
      · 服务在跑、实时保护被单独关掉是常见状态 → 要看 `RealTimeProtectionEnabled`
      · 「全关闭」是 8 个组件的事，只报一个总数用户看不出还差哪几个
        → 另外返回 `disabled`（已禁用的组件名）与 `remaining`（没禁掉的）。

    另外两个**给用户看的结论字段**（用户 2026-10-12 反馈「关了 Defender 但看起来没生效」）：
      · `effectively_off` —— 实时保护与防病毒是否**都确实关着**（三态，读不到为 None）
      · `self_heal` / `sticky_remaining` —— 把「Windows 会自己改回」的组件
        （`_DEF_SELF_HEAL`）与「真的没禁成」的分开，界面才能说实话。
    """
    ok, out = _mp_run(
        "$s = Get-MpComputerStatus; "
        "'{0}|{1}|{2}' -f $s.RealTimeProtectionEnabled,"
        "$s.AntivirusEnabled,$s.IsTamperProtected")
    start = _svc_start("WinDefend")
    # WD 服务当前是否运行中（SERVICE_RUNNING）；查不到为 None（三态，别退化成默认）
    wd_running = svc_running("WinDefend")
    # 全关闭进度：逐个读 Start，4 = 已禁用
    starts = {n: _svc_start(n) for n, _k, _d, _x in _DEF_COMPONENTS}
    disabled = [n for n, v in starts.items() if v == 4]
    remaining = [n for n, v in starts.items() if v != 4]
    # ⚠️ 有些组件**会被 Windows 自己改回**（WaaSMedicSvc 由更新医疗定期恢复成手动），
    #    把它们和「真的没禁成」混在一句里报，用户会永远看到「8 个里还差 1 个」，
    #    以为工具没生效。这里分开算，并给出「是否已实际关闭」的结论字段。
    self_heal = [n for n in remaining if n in _DEF_SELF_HEAL]
    sticky = [n for n in remaining if n not in _DEF_SELF_HEAL]
    base = {"start": start, "wd_running": wd_running, "svc_starts": starts,
            "disabled": disabled, "remaining": remaining,
            "self_heal": self_heal, "sticky_remaining": sticky,
            "n_disabled": len(disabled), "n_total": len(_DEF_COMPONENTS)}
    if not ok:
        # 读不到（Defender 被移除 / 第三方杀软接管 / 权限不足）→
        # 退回「服务是否禁用」，并如实标注这是退化的判据。
        base.update({"enabled": None if start is None else int(start) < 4,
                     "realtime": None, "tamper": None,
                     # 读不到实时保护 → 无法断言「已实际关闭」（三态，别退化成默认值）
                     "effectively_off": None,
                     "note": out or "读不到 Defender 状态"})
        return base
    parts = (out or "").strip().splitlines()
    parts = parts[-1].split("|") if parts else []

    def _b(x):
        return x.strip().lower() == "true"

    rt = _b(parts[0]) if parts and parts[0].strip() else None
    av = _b(parts[1]) if len(parts) > 1 and parts[1].strip() else None
    tp = _b(parts[2]) if len(parts) > 2 and parts[2].strip() else None
    # 「已实际关闭」= 实时保护与防病毒**都确实关着**。篡改防护是防「改设置」的
    # 开关，它开着不代表防护还在（本机实测：实时/防病毒已关、篡改防护 False）。
    # 两者都关 → Defender 实际上已经不起作用了，这才是用户要看的结论。
    base.update({"enabled": rt, "realtime": rt, "antivirus": av,
                 "tamper": tp, "note": "",
                 "effectively_off": (rt is False) and (av is not True)})
    return base










# process / memory
def list_processes(limit=200):
    """进程列表：名称 / PID / 内存 / exe / CPU% / GPU%。

    ⚠️ 已改为直接走 `procs_fast`（纯 ctypes Toolhelp 快照，<10ms）。
    原 PowerShell CIM 实现（Get-CimInstance × 2）首次调用 ~8 秒，纯拖慢首帧；
    两者返回结构完全一致。唯一差异是 CPU% 语义：procs_fast 用两次采样差值，
    首次调用 CPU% 为 None（需第二次采样才有值），界面已按「取不到显示 —」容错。
    """
    return procs_fast(limit)








def _k32_gpmi():
    """GetProcessMemoryInfo：Win7+ 在 kernel32 里叫 K32GetProcessMemoryInfo，
    签名必须声明：不声明时 HANDLE 参数按 C int 传，64 位句柄会被截断，
    调用静默失败（内存一栏永远读成 0）。

    """
    global _GPMI_FN
    try:
        return _GPMI_FN
    except NameError:
        pass
    try:
        _GPMI_FN = getattr(_k32, "K32GetProcessMemoryInfo")
    except AttributeError:
        _GPMI_FN = ctypes.WinDLL("psapi").GetProcessMemoryInfo
    _GPMI_FN.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.DWORD]
    _GPMI_FN.restype = wt.BOOL
    return _GPMI_FN


def procs_fast(limit=60):
    """进程快照：名称 / PID / 内存 / exe / CPU% / GPU%，纯 ctypes（<10ms）。
    """
    temp_sampler_start()      # GPU per-pid 靠常驻采样线程喂养，这里确保它已启动
    k32 = _k32
    gpmi = _k32_gpmi()
    snap = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if _bad_handle(snap):                 # INVALID_HANDLE_VALUE（见 _bad_handle）
        return []
    rows = []
    try:
        e = _PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            rows.append((e.th32ProcessID, e.szExeFile))
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)

    now = time.monotonic()
    ncpu = max(1, os.cpu_count() or 1)
    out = []
    for pid, exe in rows:
        name = exe or "System"
        mem, cpu, exepath = 0, None, ""
        h = k32.OpenProcess(_PROC_QUERY_LIMITED, False, pid)
        if h:
            try:
                pmc = _PROCESS_MEMORY_COUNTERS()
                pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
                if gpmi(h, ctypes.byref(pmc), pmc.cb):
                    mem = int(pmc.WorkingSetSize)
                buf = ctypes.create_unicode_buffer(1024)
                sz = ctypes.c_ulong(1024)
                if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                    exepath = buf.value
                kt = ctypes.c_ulonglong()
                ut = ctypes.c_ulonglong()
                x1 = ctypes.c_ulonglong()
                x2 = ctypes.c_ulonglong()
                if k32.GetProcessTimes(h, ctypes.byref(x1), ctypes.byref(x2),
                                       ctypes.byref(kt), ctypes.byref(ut)):
                    prev = _PROC_PREV.get(pid)
                    if prev and now > prev[2]:
                        d_cpu = ((kt.value + ut.value) - (prev[0] + prev[1])) / 1e7
                        cpu = max(0.0, min(100.0,
                                           d_cpu / (now - prev[2]) / ncpu * 100.0))
                    _PROC_PREV[pid] = (kt.value, ut.value, now)
            except Exception:
                pass
            finally:
                k32.CloseHandle(h)
        out.append({"name": name, "pid": int(pid), "mem": mem, "exe": exepath,
                    "cpu": cpu, "gpu": None})

    # 已消失的进程把 CPU 基准一起清掉，防止字典无限增长
    if len(_PROC_PREV) > len(rows) * 2 + 64:
        alive = {pid for pid, _ in rows}
        for pid in [p for p in _PROC_PREV if p not in alive]:
            _PROC_PREV.pop(pid, None)

    # GPU 占用（同 list_processes 口径）
    gpu_ok = _gpu_conn.get("last") is not None
    for p in out:
        v = _GPU_BY_PID.get(p["pid"])
        if v:
            p["gpu"] = round(v, 1)
        elif gpu_ok:
            p["gpu"] = 0.0
    out.sort(key=lambda x: -x["mem"])
    return out[:limit]


def proc_alive_name(pid):
    """只读：pid 是否存活 + 当前映像名（Toolhelp 快照，不 OpenProcess、不注入）。

    返回 `{alive: bool, name: str}`。D2「进程退出后自动关机」用它做每秒级轮询：
    绑定时的名字与检测到的名字不一致，说明原进程已退出、PID 被别的进程复用了
    （Windows 的 PID 会被回收重用，只判 `alive` 会把新进程当成老进程）。
    快照本身失败时**保守返回 alive=True**：宁可下一拍再判，也不误触发关机。
    """
    pid = int(pid)
    k32 = _k32
    snap = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if _bad_handle(snap):
        return {"alive": True, "name": ""}
    try:
        e = _PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if int(e.th32ProcessID) == pid:
                return {"alive": True, "name": (e.szExeFile or "")}
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return {"alive": False, "name": ""}


def sample_process(pid):
    """单进程轻量采样（纯 ctypes，<10ms），A4 泄漏监控用。

    返回 `{pid, mem:int, threads:int, handles:int|None, alive:bool}`。
    `handles=None` 表示句柄读不到（GetProcessHandleCount 失败 / 系统进程）；
    `alive=False` 表示进程已退出或无权限打开（保守视为已退出）。
    """
    pid = int(pid)
    k32 = _k32
    h = k32.OpenProcess(_PROC_QUERY_LIMITED, False, pid)
    if not h:
        return {"pid": pid, "mem": 0, "threads": 0, "handles": None, "alive": False}
    mem = 0
    try:
        pmc = _PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
        if _k32_gpmi()(h, ctypes.byref(pmc), pmc.cb):
            mem = int(pmc.WorkingSetSize)
    finally:
        k32.CloseHandle(h)
    threads = 0
    snap = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not _bad_handle(snap):
        try:
            e = _PROCESSENTRY32W()
            e.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = k32.Process32FirstW(snap, ctypes.byref(e))
            while ok:
                if int(e.th32ProcessID) == pid:
                    threads = int(e.cntThreads)
                    break
                ok = k32.Process32NextW(snap, ctypes.byref(e))
        finally:
            k32.CloseHandle(snap)
    return {"pid": pid, "mem": mem, "threads": threads,
            "handles": get_process_handle_count(pid), "alive": True}



_rm.RmStartSession.argtypes = [ctypes.POINTER(wt.DWORD), wt.DWORD,
                               ctypes.c_wchar_p]
_rm.RmStartSession.restype = wt.DWORD
_rm.RmRegisterResources.argtypes = [wt.DWORD, wt.UINT,
                                    ctypes.POINTER(ctypes.c_wchar_p),
                                    wt.UINT, ctypes.c_void_p,
                                    wt.UINT, ctypes.c_void_p]
_rm.RmRegisterResources.restype = wt.DWORD
_rm.RmGetList.argtypes = [wt.DWORD, ctypes.POINTER(wt.UINT),
                          ctypes.POINTER(wt.UINT),
                          ctypes.POINTER(RM_PROCESS_INFO),
                          ctypes.POINTER(wt.DWORD)]
_rm.RmGetList.restype = wt.DWORD
_rm.RmEndSession.argtypes = [wt.DWORD]
_rm.RmEndSession.restype = wt.DWORD
_k32.TerminateProcess.argtypes = [ctypes.c_void_p, wt.UINT]
_k32.TerminateProcess.restype = wt.BOOL







def file_lockers(path):
    """只读 RM 查占用：返回占用 path 的进程列表。

    返回 [{"pid","name","path","type","critical"}]；无占用返回 []；
    失败 raise RuntimeError(中文)。会话在 finally 里结束，不保留句柄。
    """
    if not path:
        raise RuntimeError("请先指定要查询的文件或目录路径")
    path = os.path.abspath(os.path.expandvars(str(path).strip().strip('"')))
    if not os.path.exists(path):
        raise RuntimeError("路径不存在：%s" % path)

    session = wt.DWORD(0)
    key = (ctypes.c_wchar * (CCH_RM_SESSION_KEY + 1))()
    rc = _rm.RmStartSession(ctypes.byref(session), 0, key)
    if rc != 0:
        raise RuntimeError("无法启动 Restart Manager 会话（错误码 %d）" % rc)
    try:
        files = (ctypes.c_wchar_p * 1)(path)
        rc = _rm.RmRegisterResources(session.value, 1, files, 0, None, 0, None)
        if rc != 0:
            raise RuntimeError("注册资源失败（错误码 %d）" % rc)
        infos = _rm_get_list(session.value)
        if infos is None:
            raise RuntimeError("读取占用进程列表失败")
        out = []
        for info in infos:
            pid = int(info.Process.dwProcessId)
            atype = int(info.ApplicationType)
            app = info.strAppName or ""
            svc = info.strServiceShortName or ""
            exe_path = _process_image_path(pid) or ""
            name = os.path.basename(exe_path) if exe_path else (svc or app or "未知进程")
            critical = atype == _RM_APP_RM_CRITICAL or name.lower() in _RM_CRITICAL
            out.append({"pid": pid, "name": name, "path": exe_path,
                        "type": atype, "critical": critical})
        return out
    finally:
        _rm.RmEndSession(session.value)



























# network
def net_diagnose():
    steps = []

    def add(name, ok, detail):
        steps.append({"name": name, "ok": ok, "detail": detail})

    # 4 个 PowerShell 查询合并成一次进程启动（原来 4 次 ps 各 1.5~2.5s = 8s+），
    # 并与 ping / nslookup / netsh 并行跑 → 整段从 8s 降到 ~3s。
    # ⚠️ PowerShell 的**单引号不插值**。网卡那行必须用双引号才会展开变量
    #    （早先写成单引号，界面上「网卡状态」的详情永远是一串 $($_.Name)|...）。
    _script = (
        "$a = (Get-NetAdapter | Where-Object Status -eq 'Up' | "
        'ForEach-Object { "$($_.Name)|$($_.LinkSpeed)|$($_.InterfaceDescription)" }) -join "`n";'
        "$b = (Get-NetIPConfiguration | Where-Object {$_.IPv4Address} | "
        "ForEach-Object { $_.InterfaceAlias + ' IP=' + $_.IPv4Address.IPAddress + "
        "' GW=' + $_.IPv4DefaultGateway.NextHop }) -join '; ';"
        "$c = (Get-DnsClientServerAddress -AddressFamily IPv4 | "
        "Where-Object {$_.ServerAddresses} | "
        "ForEach-Object { $_.InterfaceAlias + ' DNS=' + ($_.ServerAddresses -join ',') }) -join '; ';"
        "$d = (Get-NetFirewallProfile | ForEach-Object { $_.Name + '=' + $_.Enabled }) -join '; ';"
        "Write-Output ('@@A@@' + $a); Write-Output ('@@B@@' + $b); "
        "Write-Output ('@@C@@' + $c); Write-Output ('@@D@@' + $d)"
    )
    import concurrent.futures as _cf
    _out = ""
    _prc, _pout = -1, ""
    _nrc, _nout = -1, ""
    _wrc, _wout = -1, ""
    with _cf.ThreadPoolExecutor(max_workers=4) as _ex:
        _f_ps = _ex.submit(ps, _script, 30)
        _f_ping = _ex.submit(run, ["ping", "-n", "1", "-w", "1500", "114.114.114.114"], 10)
        _f_ns = _ex.submit(run, ["nslookup", "www.baidu.com"], 10)
        _f_ws = _ex.submit(run, ["netsh", "winsock", "show", "catalog"], 10)
        try:
            _rc, _out = _f_ps.result(timeout=35)
        except Exception:
            _out = ""
        try:
            _prc, _pout = _f_ping.result(timeout=12)
        except Exception:
            _prc, _pout = -1, ""
        try:
            _nrc, _nout = _f_ns.result(timeout=12)
        except Exception:
            _nrc, _nout = -1, ""
        try:
            _wrc, _wout = _f_ws.result(timeout=12)
        except Exception:
            _wrc, _wout = -1, ""

    _parts = {"A": [], "B": "", "C": "", "D": ""}
    for _ln in (_out or "").splitlines():
        _ln = _ln.rstrip("\r")
        if _ln.startswith("@@A@@"):
            _parts["A"].append(_ln[5:])
        elif _ln.startswith("@@B@@"):
            _parts["B"] = _ln[5:].strip()
        elif _ln.startswith("@@C@@"):
            _parts["C"] = _ln[5:].strip()
        elif _ln.startswith("@@D@@"):
            _parts["D"] = _ln[5:].strip()
    out = "\n".join(_parts["A"])

    adapters = []
    for _l in (out or "").splitlines():
        _l = _l.strip()
        if "|" not in _l:
            continue
        _p = _l.split("|")
        _nm = _p[0].strip()
        if not _nm:
            continue
        _txt = _nm
        _spd = _p[1].strip() if len(_p) > 1 else ""
        if _spd:
            try:                              # LinkSpeed 是 bps 数字，转成好读的单位
                _bps = int(_spd)
                _txt += "（%s）" % ("%.1f Gbps" % (_bps / 1e9) if _bps >= 1e9 else
                                    "%.0f Mbps" % (_bps / 1e6) if _bps >= 1e6 else
                                    "%d bps" % _bps)
            except ValueError:
                _txt += "（%s）" % _spd
        _desc = _p[2].strip() if len(_p) > 2 else ""
        if _desc and _desc.lower() != _nm.lower():
            _txt += " " + _desc       # 型号：Intel(R) Ethernet Connection 之类
        adapters.append(_txt)
    add("网卡状态", bool(adapters),
        ("; ".join(adapters) if adapters else "未检测到已连接(Up)的网卡"))

    ipinfo = _parts["B"]
    add("IP / 网关配置", bool(re.search(r"IP=\d+\.\d+\.\d+\.\d+", ipinfo)),
        ipinfo or "未获取到 IPv4 配置")

    add("DNS 服务器", bool(_parts["C"]), _parts["C"] or "未配置 DNS")

    hosts = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                         r"System32\drivers\etc\hosts")
    hosts_ok, hosts_note = True, "正常"
    try:
        with open(hosts, "r", encoding="utf-8", errors="ignore") as f:
            lines = [l.strip() for l in f if l.strip() and not l.strip().startswith("#")]
        if lines:
            hosts_ok = False
            hosts_note = "hosts 有 %d 条自定义记录(可能被篡改)" % len(lines)
        else:
            hosts_note = "无自定义记录"
    except Exception as e:
        hosts_note = "无法读取: %s" % e
    add("HOSTS 文件", hosts_ok, hosts_note)

    ex, typ, data = reg_read(r"HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Internet Settings",
                             "ProxyEnable")
    proxy_on = bool(ex and int(data or 0) == 1)
    add("系统代理", not proxy_on, "已启用代理(可能异常)" if proxy_on else "未启用代理")

    add("防火墙状态", True, _parts["D"] or "未知")

    add("外网连通(ping 114.114.114.114)",
        _prc == 0 and ("TTL" in _pout.upper()),
        "可达" if _prc == 0 and "TTL" in _pout.upper() else "不可达")

    add("DNS 解析(www.baidu.com)",
        _nrc == 0 and "Address" in _nout,
        "解析正常" if _nrc == 0 else "解析失败")

    lsp = len([l for l in _wout.splitlines() if l.strip()])
    add("Winsock/LSP 协议链", lsp < 120, "条目 %d" % lsp)

    score = sum(1 for s in steps if s["ok"])
    return {"steps": steps, "score": score, "total": len(steps)}


REPAIR_ACTIONS = {
    "flushdns": ("刷新 DNS 解析缓存", [["ipconfig", "/flushdns"]]),
    "release": ("释放 IP 地址", [["ipconfig", "/release"]]),
    "renew": ("重新获取 IP 地址", [["ipconfig", "/renew"]]),
    "registerdns": ("重新注册 DNS", [["ipconfig", "/registerdns"]]),
    "arpr": ("清除 ARP 缓存", [["arp", "-d", "*"]]),
    "route": ("重置路由表", [["route", "-f"]]),
    "winsock": ("重置 Winsock 目录", [["netsh", "winsock", "reset"]]),
    "tcpip": ("重置 TCP/IP 协议栈", [["netsh", "int", "ip", "reset"]]),
    "ipv4": ("重置 IPv4 协议栈", [["netsh", "int", "ipv4", "reset"]]),
    "firewall": ("重置防火墙规则", [["netsh", "advfirewall", "reset"]]),
}


def net_repair(keys):
    results = []
    for k in keys:
        if k not in REPAIR_ACTIONS:
            continue
        label, cmds = REPAIR_ACTIONS[k]
        ok = True
        for c in cmds:
            rc, out = run(c, timeout=60)
            ok = ok and (rc == 0 or rc == 1)
        results.append({"key": k, "name": label, "ok": ok})
    return results


# DNS test
import random




def _dns_raw_query(ip, domain="www.baidu.com", timeout=2.5):
    """Send a minimal UDP DNS A-record query, return (ok, latency_ms, answer_ip).
    """
    sock = None
    try:
        fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
        sock = socket.socket(fam, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        qname = b"".join(bytes([len(label)]) + label.encode("utf-8")
                        for label in domain.split(".")) + b"\x00"
        req = struct.pack(">HHHHHH", random.randint(0, 0xFFFF), 0x0100, 1, 0, 0, 0) + qname + struct.pack(">HH", 1, 1)
        t0 = time.perf_counter()
        sock.sendto(req, (ip, 53))
        data, _ = sock.recvfrom(512)
        ms = int((time.perf_counter() - t0) * 1000)
        flags = struct.unpack_from(">H", data, 2)[0]
        rcode = flags & 0x0F
        qdcount = struct.unpack_from(">H", data, 4)[0]
        ancount = struct.unpack_from(">H", data, 6)[0]

        # skip question section
        idx = 12
        for _ in range(qdcount):
            while True:
                length = data[idx]
                if length & 0xC0 == 0xC0:
                    idx += 2
                    break
                idx += 1
                if length == 0:
                    break
                idx += length
            idx += 4  # qtype + qclass

        # parse A-record answers
        answer = None
        for _ in range(ancount):
            if idx + 1 >= len(data):
                break
            while True:
                length = data[idx]
                if length & 0xC0 == 0xC0:
                    idx += 2
                    break
                idx += 1
                if length == 0:
                    break
                idx += length
            if idx + 10 > len(data):
                break
            typ, cls, ttl, rdlen = struct.unpack_from(">HHIH", data, idx)
            idx += 10
            if typ == 1 and rdlen == 4 and idx + 4 <= len(data):
                answer = ".".join(str(b) for b in data[idx:idx + 4])
            idx += rdlen

        return rcode == 0 and ancount > 0, ms, answer
    except Exception:
        return False, None, None
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass




















# 常见蓝屏停止码 → (英文名, 中文可能原因)。只列家用机上真会遇到的，
# 免得表格塞满冷门码；查不到的码照常显示，只是没有解释。
BSOD_CODES = {
    0x0000000A: ("IRQL_NOT_LESS_OR_EQUAL", "驱动在错误的中断级别访问内存，多为驱动 Bug"),
    0x0000001A: ("MEMORY_MANAGEMENT", "内存管理错误：内存条不良或驱动越界"),
    0x0000001E: ("KMODE_EXCEPTION_NOT_HANDLED", "内核模式异常，常见于驱动与杀软冲突"),
    0x00000019: ("BAD_POOL_HEADER", "内存池被写坏，通常是第三方驱动"),
    0x00000024: ("NTFS_FILE_SYSTEM", "NTFS 文件系统错误：硬盘坏道或数据线接触不良"),
    0x0000003B: ("SYSTEM_SERVICE_EXCEPTION", "系统服务异常，显卡/杀软驱动常见"),
    0x00000050: ("PAGE_FAULT_IN_NONPAGED_AREA", "访问不存在的内存页：内存条或驱动"),
    0x0000007B: ("INACCESSIBLE_BOOT_DEVICE", "启动设备不可访问：存储驱动或 BIOS 设置"),
    0x0000007E: ("SYSTEM_THREAD_EXCEPTION_NOT_HANDLED", "系统线程异常，驱动问题居多"),
    0x0000008E: ("KERNEL_MODE_EXCEPTION_NOT_HANDLED", "内核异常，驱动或内存"),
    0x0000009F: ("DRIVER_POWER_STATE_FAILURE", "驱动没处理好睡眠/唤醒，网卡/蓝牙驱动常见"),
    0x000000C2: ("BAD_POOL_CALLER", "驱动错误调用内存池"),
    0x000000D1: ("DRIVER_IRQL_NOT_LESS_OR_EQUAL", "驱动访问非法内存地址"),
    0x000000EF: ("CRITICAL_PROCESS_DIED", "关键进程被杀：系统文件损坏或恶意软件"),
    0x000000F4: ("CRITICAL_OBJECT_TERMINATION", "关键对象终止：硬盘故障或内存不良"),
    0x00000116: ("VIDEO_TDR_FAILURE", "显卡驱动超时无响应：重装/降级显卡驱动"),
    0x00000124: ("WHEA_UNCORRECTABLE_ERROR", "硬件报错（CPU/内存/电源/过热），先查散热与内存"),
    0x00000133: ("DPC_WATCHDOG_VIOLATION", "驱动占用 CPU 过久：SSD 固件/网卡驱动常见"),
    0x00000139: ("KERNEL_SECURITY_CHECK_FAILURE", "内核检测到数据结构损坏，多为驱动"),
    0xC000021A: ("STATUS_SYSTEM_PROCESS_TERMINATED", "关键系统进程被终止"),
}


def bsod_analyze(limit=30):
    """蓝屏记录：事件日志 1001（BugCheck）+ 事件 41（异常关机）+ Minidump 文件。
    ⚠️ 不自己解析 .dmp：minidump 是微软私有格式，要遍历 stream 才能拿停止码
    （不同系统版本还不一样）；而**事件 1001 里系统已经写好了**停止码和四个
    参数，直接读官方的，别去猜二进制。

    """
    events = []
    script = (
        "Get-WinEvent -FilterHashtable @{LogName='System'; Id=1001} "
        "-MaxEvents %d -ErrorAction SilentlyContinue | "
        "Where-Object { $_.ProviderName -like '*SystemErrorReporting*' } | "
        "ForEach-Object { \"$($_.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss'))`t"
        "$($_.Message -replace '\\s+',' ')\" }" % max(1, limit)
    )
    rc, out = ps(script, timeout=60)
    for line in (out or "").splitlines():
        line = line.strip()
        if "\t" not in line:
            continue
        ts, msg = line.split("\t", 1)
        m = re.search(r"0x([0-9a-fA-F]{8})", msg)
        if not m:
            continue
        code = int(m.group(1), 16)
        name, hint = BSOD_CODES.get(code, ("", ""))
        # 参数形如 (0xffffffffc0000005, 0xfffff80012345678, ...)
        pm = re.search(r"\(([^)]*0x[^)]*)\)", msg)
        params = [x.strip() for x in pm.group(1).split(",")] if pm else []
        events.append({"ts": ts.strip(), "code": code,
                       "code_s": "0x%08X" % code, "name": name, "hint": hint,
                       "params": params[:4]})
    # 异常关机（事件 41）：没有转储的掉电/死机也能被记到
    rc2, out2 = ps("Get-WinEvent -FilterHashtable @{LogName='System'; Id=41} "
                   "-MaxEvents %d -ErrorAction SilentlyContinue | "
                   "ForEach-Object { $_.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss') }"
                   % max(1, limit), timeout=45)
    hard = [x.strip() for x in (out2 or "").splitlines() if x.strip()]
    # Minidump 目录（默认要管理员才能读；读不到 ≠ 没有）
    dump_dir = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Minidump")
    dump_count = None
    try:
        dump_count = len([f for f in os.listdir(dump_dir)
                          if f.lower().endswith(".dmp")])
    except OSError:
        dump_count = None            # None = 读不到（权限），不是 0
    top = {}
    for e in events:
        top[e["code_s"]] = top.get(e["code_s"], 0) + 1
    top_sorted = sorted(top.items(), key=lambda kv: -kv[1])
    if events:
        e0 = events[0]
        common = top_sorted[0][0] if top_sorted else e0["code_s"]
        common_hint = BSOD_CODES.get(int(common, 16), ("", ""))[1] or "未知停止码"
        verdict = ("近 %d 次蓝屏，最近一次 %s（%s）；最常见 %s × %d 次"
                   % (len(events), e0["ts"], e0["code_s"], common,
                      top.get(common, 0)))
        advice = ([e0["hint"]] if e0["hint"] else []) + [
            "最常见停止码 %s：%s" % (common, common_hint),
            "先更新显卡/网卡/芯片组驱动，再跑一次内存检测（mdsched.exe）。",
            "若集中出现在睡眠唤醒后，重点查网卡与蓝牙驱动的电源管理。",
        ]
    elif hard:
        verdict = "没有蓝屏转储，但有 %d 次异常关机记录" % len(hard)
        advice = ["这类记录通常是直接掉电 / 死机 / 过热，系统来不及写转储。",
                  "先查电源（尤其老化电源/笔记本电池）与散热（风扇积灰、硅脂干涸）。",
                  "若偶尔伴随重启，也可能是内存条接触不良。"]
    else:
        verdict = "没查到蓝屏或异常关机记录"
        advice = ["系统日志里没有 BugCheck(1001) 和异常关机(41) 记录，状态正常。"]
    if dump_count is None:
        advice.append("读不到 Minidump 目录（需管理员权限），不代表没有转储文件。")
    return {"events": events, "hard_power": len(hard), "dump_count": dump_count,
            "dump_dir": dump_dir, "verdict": verdict, "advice": advice,
            "top": top_sorted}
















def deep_health_check():
    """深度体检（只读）：热节流事件 / 内存压缩 / 页面合并。

    全部为只读探测，不改任何系统设置。热节流事件走事件日志
    Kernel-Processor-Power Id=37（固件限制 CPU 频率），读不到 = 没有或权限不足。
    """
    res = {"ok": True, "thermal": [], "mem_compression": None,
           "page_combining": None}

    # ① 热节流事件（近 7 天，Kernel-Processor-Power Id=37）
    try:
        script = (
            "Get-WinEvent -FilterHashtable @{LogName='System';"
            " ProviderName='Microsoft-Windows-Kernel-Processor-Power'; Id=37} "
            "-MaxEvents 30 -ErrorAction SilentlyContinue | "
            "ForEach-Object { $_.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss') }"
        )
        _rc, out = ps(script, timeout=45)
        evts = [x.strip() for x in (out or "").splitlines() if x.strip()]
        res["thermal"] = evts
    except Exception as e:                       # noqa: BLE001
        res["thermal"] = None
        res["thermal_err"] = str(e)

    # ② 内存压缩（1=启用 0=禁用；键不存在=系统默认）
    try:
        exists, _t, data = reg_read(
            "HKLM\\SYSTEM\\CurrentControlSet\\Control\\MemoryManagement",
            "MemoryCompression")
        if exists:
            res["mem_compression"] = int(data) == 1
    except Exception:                             # noqa: BLE001
        pass

    # ③ 页面合并（DisablePageCombining：0=启用 1=禁用；键不存在=系统默认启用）
    try:
        exists, _t, data = reg_read(
            "HKLM\\SYSTEM\\CurrentControlSet\\Control\\MemoryManagement",
            "DisablePageCombining")
        if exists:
            res["page_combining"] = int(data) == 0
    except Exception:                             # noqa: BLE001
        pass

    return res


def thermal_throttle_recent(minutes=5):
    """查最近 N 分钟内的 CPU 热节流事件（Kernel-Processor-Power Id=37）。

    固件/系统因温度或功耗限制 CPU 频率时记录 Id=37。返回 {ok, count, latest}。
    读不到 = 没有或权限不足。
    """
    script = (
        "Get-WinEvent -FilterHashtable @{LogName='System';"
        " ProviderName='Microsoft-Windows-Kernel-Processor-Power'; Id=37} "
        "-MaxEvents 20 -ErrorAction SilentlyContinue | "
        "Where-Object { $_.TimeCreated -gt (Get-Date).AddMinutes(-%d) } | "
        "ForEach-Object { $_.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss') }"
    ) % int(minutes)
    try:
        _rc, out = ps(script, timeout=45)
    except Exception:                              # noqa: BLE001
        return {"ok": False, "count": 0, "latest": None, "msg": "查询失败"}
    if _rc != 0:
        return {"ok": False, "count": 0, "latest": None,
                "msg": "查询失败（PowerShell 退出码 %d）" % _rc}
    evts = [x.strip() for x in (out or "").splitlines() if x.strip()]
    return {"ok": True, "count": len(evts),
            "latest": evts[0] if evts else None}


def export_logs(path):
    """汇总日志目录下的文件成一个文本（供排障时发出去）。

    按文件名分类（操作日志 / 启动诊断 / 其他），只读，不修改任何系统设置。
    单个日志最多截断 200KB，避免导出文件过大。
    """
    logs = []
    seen = set()
    for d in (LOG_DIR, DATA_ROOT):
        if not os.path.isdir(d):
            continue
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for f in names:
            if not f.lower().endswith(".log"):
                continue
            full = os.path.join(d, f)
            if full in seen:
                continue
            seen.add(full)
            try:
                logs.append((f, full, os.path.getsize(full)))
            except OSError:
                pass
    if not logs:
        return {"ok": False, "msg": "没有可导出的日志（日志目录为空）。"}

    def _cat(name):
        n = name.lower()
        # 精确分类：新日志按文件名前缀（operation/runtime），旧日志按关键字兜底
        if n.startswith("operation") or "uninstall" in n or "update" in n \
                or "check" in n:
            return "操作日志"
        if n.startswith("runtime"):
            return "运行时日志"
        if "startup" in n or "boot" in n:
            return "启动诊断"
        return "其他日志"

    lines = ["win系统工具箱 日志汇总",
             "导出时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"), ""]
    for name, full, size in logs:
        lines.append("=" * 60)
        lines.append("[%s] %s（%d 字节）" % (_cat(name), name, size))
        lines.append("=" * 60)
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            if len(content) > 200 * 1024:
                content = content[:200 * 1024] + "\n...(截断)...\n"
            lines.append(content)
        except OSError as e:
            lines.append("读取失败：%s" % e)
        lines.append("")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    except OSError as e:
        return {"ok": False, "msg": "写入失败：%s" % e}
    return {"ok": True, "path": path, "files": len(logs)}


def read_logs(max_bytes=200 * 1024):
    """读日志文件内容供界面「查看日志」直接显示。返回 [{name, size, text}]。

    只读，不修改任何东西；单个文件最多截断 max_bytes（界面显示太长没用，
    要完整内容用「导出日志」）。
    """
    out = []
    seen = set()
    for d in (LOG_DIR, DATA_ROOT):
        if not os.path.isdir(d):
            continue
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for f in names:
            if not f.lower().endswith(".log"):
                continue
            full = os.path.join(d, f)
            if full in seen:
                continue
            seen.add(full)
            try:
                size = os.path.getsize(full)
                with open(full, "r", encoding="utf-8", errors="replace") as fh:
                    content = fh.read()
            except OSError:
                continue
            if len(content) > max_bytes:
                content = content[:max_bytes] + "\n...(已截断，完整请用「导出日志」)..."
            out.append({"name": f, "size": size, "text": content})
    return out


def boot_analysis(limit=12):
    """开机耗时分析：诊断性能日志的事件 100（每次启动总耗时）+ 101（拖慢启动的应用）。

    ⚠️ 用 `ToXml()` 从 `EventData/Data@Name` 取值，**不解析 Message** ——
    中文系统的 Message 是「启动时间 :  12345ms」这种本地化文案，各版本还不
    一样；XML 里的 `BootTime` / `MainPathBootTime` 这些 Name 是稳定的。
    （这条日志默认开启，不需要额外配置。）
    """
    boots, slow = [], []
    script = (
        "$ErrorActionPreference='SilentlyContinue'; "
        "$es = Get-WinEvent -LogName 'Microsoft-Windows-Diagnostics-Performance/Operational' "
        "-MaxEvents 400; "
        "$b = $es | Where-Object { $_.Id -eq 100 } | Select-Object -First %d; "
        "foreach ($e in $b) {"
        "  $x = [xml]$e.ToXml(); $d = @{};"
        "  foreach ($n in $x.Event.EventData.Data) { $d[$n.Name] = $n.'#text' };"
        "  \"B|$($e.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss'))|$($d['BootTime'])"
        "|$($d['MainPathBootTime'])|$($d['BootPostBootTime'])\" }; "
        "$s = $es | Where-Object { $_.Id -eq 101 } | Select-Object -First 40; "
        "foreach ($e in $s) {"
        "  $x = [xml]$e.ToXml(); $d = @{};"
        "  foreach ($n in $x.Event.EventData.Data) { $d[$n.Name] = $n.'#text' };"
        "  \"S|$($d['Name'])|$($d['Path'])|$($d['TotalTime'])\" }" % max(1, limit)
    )
    rc, out = ps(script, timeout=90)
    for line in (out or "").splitlines():
        line = line.strip()
        p = line.split("|")
        if len(p) < 2:
            continue
        if p[0] == "B" and len(p) >= 5:
            def _ms(v):
                try:
                    return int(float(v))
                except (TypeError, ValueError):
                    return None
            boots.append({"ts": p[1], "boot_ms": _ms(p[2]),
                          "main_ms": _ms(p[3]), "post_ms": _ms(p[4])})
        elif p[0] == "S" and len(p) >= 4:
            try:
                ms = int(float(p[3]))
            except (TypeError, ValueError):
                continue
            slow.append({"name": p[1] or "（未记录名称）", "path": p[2] or "", "ms": ms})
    boots = [x for x in boots if x["boot_ms"]]
    slow.sort(key=lambda x: -x["ms"])
    # 同一程序多次出现时合并（取最慢那次）
    merged = {}
    for x in slow:
        k = (x["name"] or "").lower()
        if k not in merged or x["ms"] > merged[k]["ms"]:
            merged[k] = x
    slow = sorted(merged.values(), key=lambda x: -x["ms"])[:12]

    verdict, advice = "", []
    if boots:
        avg = sum(x["boot_ms"] for x in boots) / len(boots) / 1000.0
        worst = max(boots, key=lambda x: x["boot_ms"])
        last = boots[0]
        verdict = ("近 %d 次开机平均 %.1f 秒，最近一次 %.1f 秒，最慢 %.1f 秒"
                   % (len(boots), avg, (last["boot_ms"] or 0) / 1000.0,
                      (worst["boot_ms"] or 0) / 1000.0))
        if avg >= 60:
            advice.append("平均超过 60 秒，偏慢：优先看下面的「拖慢启动的程序」，"
                          "以及在「启动项」里停掉不用的自启软件。")
        elif avg >= 30:
            advice.append("30~60 秒属于常见区间；装了机械硬盘或自启软件多时会偏慢。")
        else:
            advice.append("启动速度正常。")
        if slow:
            advice.append("最拖时间的是「%s」（%.1f 秒）—— 不常用就禁掉自启。"
                          % (slow[0]["name"], slow[0]["ms"] / 1000.0))
    else:
        verdict = "没有读到开机耗时记录"
        advice.append("这条日志默认开启，但部分精简系统/优化工具会关掉它；"
                      "读不到不代表开机快。")
    if slow and not boots:
        advice.append("只读到了「拖慢启动的程序」（%d 个），没有总耗时记录。" % len(slow))
    return {"boots": boots, "slow": slow, "verdict": verdict, "advice": advice}


# 常用日志（前 3 个是所有 Windows 都有的，后面几个按需存在）
EVENT_LOGS = (
    ("System", "系统"),
    ("Application", "应用程序"),
    ("Setup", "安装"),
    ("Microsoft-Windows-WindowsUpdateClient/Operational", "Windows 更新"),
    ("Microsoft-Windows-TaskScheduler/Operational", "计划任务"),
    ("Microsoft-Windows-Diagnostics-Performance/Operational", "启动性能"),
)

EVENT_LEVELS = ((0, "全部"), (1, "严重"), (2, "错误"), (3, "警告"), (4, "信息"))


def event_query(log_name="System", level=0, limit=200, keyword=""):
    """通用事件日志查询（只读）。
    """
    log_name = str(log_name or "System")
    try:
        lim = max(1, min(int(limit or 200), 2000))
        lvl = int(level or 0)
    except (TypeError, ValueError):
        lim, lvl = 200, 0
    # 只允许白名单里的日志名，避免把用户输入直接拼进 PowerShell
    if log_name not in [x[0] for x in EVENT_LOGS]:
        log_name = "System"
    _fh = "LogName='%s'" % log_name
    if lvl:
        _fh += "; Level=%d" % lvl
    script = ("$ErrorActionPreference='SilentlyContinue'; "
              "Get-WinEvent -FilterHashtable @{%s} -MaxEvents %d | "
              "ForEach-Object { $m = ($_.Message -replace '\\s+',' '); "
              "if ($m.Length -gt 300) { $m = $m.Substring(0,300) + '…' }; "
              "\"$($_.TimeCreated.ToString('MM-dd HH:mm:ss'))`t"
              "$($_.LevelDisplayName)`t$($_.ProviderName)`t$($_.Id)`t$m\" }"
              % (_fh, lim))
    rc, out = ps(script, timeout=90)
    rows = []
    kw = (keyword or "").strip().lower()
    for line in (out or "").splitlines():
        p = line.split("\t")
        if len(p) < 5:
            continue
        rec = {"ts": p[0].strip(), "level": p[1].strip(),
               "source": p[2].strip(), "id": p[3].strip(), "msg": "\t".join(p[4:]).strip()}
        if kw and kw not in (rec["msg"] + " " + rec["source"] + " " + rec["id"]).lower():
            continue
        rows.append(rec)
    # 三种"没有结果"要分开说，否则用户分不清「日志没记录」和「筛选太严」
    if not (out or "").strip():
        err = "该日志没有记录，或这条日志在这台机器上未启用"
    elif not rows:
        err = "有记录，但没有符合当前筛选条件的"
    else:
        err = ""
    return {"rows": rows, "log": log_name, "level": lvl, "limit": lim,
            "keyword": keyword or "", "error": err}






















































def net_port_kill(pid):
    """按 PID 结束进程（端口占用清理用）。返回 (ok, msg)。
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False, "PID 无效"
    if pid <= 4:
        return False, "系统核心进程（PID %d）不允许结束" % pid
    _safe = {"system", "system idle process", "registry", "smss", "csrss",
             "wininit", "winlogon", "services", "lsass", "svchost"}
    try:
        rc, out = ps("(Get-Process -Id %d -ErrorAction SilentlyContinue).ProcessName" % pid,
                     timeout=15)
        name = (out or "").strip().lower()
        if name in _safe:
            return False, "系统关键进程 %s 不允许结束" % name
    except Exception:
        pass
    rc, out = ps("Stop-Process -Id %d -Force -ErrorAction SilentlyContinue; "
                 "if (Get-Process -Id %d -ErrorAction SilentlyContinue) { 'STILL' } else { 'GONE' }"
                 % (pid, pid), timeout=20)
    if "GONE" in (out or ""):
        return True, "已结束进程（PID %d）" % pid
    return False, "结束失败：权限不足或进程已受保护"


















_CUSTOM_JUNK = os.path.join(DATA, "custom_junk.json")


def custom_junk_load():
    """用户自定义清理项（只读；文件缺失 / 损坏返回 []）。"""
    try:
        with open(_CUSTOM_JUNK, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, list):
            return [x for x in d if isinstance(x, dict) and x.get("path")]
    except (OSError, ValueError):
        pass
    return []


def custom_junk_save(items):
    try:
        with open(_CUSTOM_JUNK, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        return True
    except OSError:
        return False


def custom_junk_add(name, path, level="ok"):
    """新增自定义清理项（递归清理该目录内文件）。返回 (ok, msg)。"""
    path = (path or "").strip().strip('"').rstrip("\\/")
    if not path:
        return False, "路径不能为空"
    items = custom_junk_load()
    if any((i.get("path") or "").rstrip("\\/") == path for i in items):
        return False, "该路径已存在"
    import uuid
    item = {
        "id": "custom_" + uuid.uuid4().hex[:8],
        "name": (name or "").strip() or os.path.basename(path) or path,
        "path": path, "kind": "clear", "group": "自定义",
        "level": level if level in ("ok", "caution") else "ok",
        "what": "用户自定义清理项",
    }
    items.append(item)
    return (True, "") if custom_junk_save(items) else (False, "保存失败")


def custom_junk_del(cid):
    items = [i for i in custom_junk_load() if i.get("id") != cid]
    return custom_junk_save(items)


def junk_targets(age_scale=1.0):
    """可清理项清单（分类：常规清理 / 浏览器缓存 / 系统缓存 + 用户自定义）。
    """
    win = os.environ.get("SystemRoot", r"C:\Windows")
    lad = os.environ.get("LOCALAPPDATA", "")
    pb = os.environ.get("ProgramData", r"C:\ProgramData")
    roa = os.environ.get("APPDATA", "")                      # Roaming
    home = os.environ.get("USERPROFILE", "")                 # 用户目录
    out = [
        # 临时文件：24 小时。**最该有阈值的一项** —— 程序正在写/待读的临时文件
        # 一旦被清掉，表现是那个程序莫名报错，而且很难联想到是清理工具干的。
        {"id": "user_temp", "name": "用户临时文件 (%TEMP%)",
         "path": os.environ.get("TEMP", ""), "kind": "clear", "group": "常规清理",
         "level": "recommend", "age": 24,
         "what": "各软件运行时产生的临时文件（安装包解包、编辑器缓存等）。"
                 "可以放心删除，正在被占用的文件会自动跳过。"},
        {"id": "win_temp", "name": "系统临时文件 (Windows\\Temp)",
         "path": os.path.join(win, "Temp"), "kind": "clear", "group": "常规清理",
         "level": "recommend", "age": 24,
         "what": "系统与软件安装/更新时留下的临时文件，删除安全。"},
        {"id": "prefetch", "name": "预读取文件 (Prefetch)",
         "path": os.path.join(win, "Prefetch"), "kind": "clear", "group": "常规清理",
         "level": "caution",
         "what": "系统为加速程序启动而预生成的读取缓存（.pf）。"
                 "删掉系统会重建，但短期内程序启动会明显变慢，一般建议保留。"},
        {"id": "wu_cache", "name": "Windows 更新缓存",
         "path": os.path.join(win, "SoftwareDistribution", "Download"),
         "kind": "clear", "group": "常规清理", "level": "recommend",
         "what": "已下载并安装完成的更新安装包，删掉不影响已经装好的更新，通常最占空间。"},
        {"id": "wu_logs", "name": "Windows 更新日志",
         "path": os.path.join(win, "Logs", "WindowsUpdate"),
         "kind": "clear", "group": "常规清理", "level": "ok",
         "what": "更新过程的记录日志，只在排查“更新失败”时才需要，平时可以清理。"},
        {"id": "win_logs", "name": "Windows 系统日志文件",
         "path": os.path.join(win, "Logs"), "kind": "clear", "group": "常规清理",
         "level": "caution",
         "what": "系统组件的运行日志（CBS、DISM、存储等）。只有排查系统故障时才需要，"
                 "正被占用的日志会自动跳过。"},
        {"id": "evtlog", "name": "Windows 事件日志 (Event Logs)",
         "path": os.path.join(win, "System32", "winevt", "Logs"),
         "kind": "evtlog", "group": "常规清理", "level": "caution",
         "what": "系统与应用的运行记录（.evtx，被系统占用，需清空系统接口；需管理员）。"
                 "清空后查不到历史事件（含安全审计），排查完故障想腾空间再清。"},
        {"id": "font_cache", "name": "字体缓存",
         "path": os.path.join(win, "ServiceProfiles", "LocalService", "AppData",
                              "Local", "FontCache"),
         "kind": "clear", "group": "常规清理", "level": "ok",
         "what": "Windows 的字体缓存数据库，删除后自动重建（首次打开字体列表会稍慢）。"},
        {"id": "minidump", "name": "系统蓝屏转储 (Minidump)",
         "path": os.path.join(win, "Minidump"), "kind": "clear", "group": "常规清理",
         "level": "ok", "age": 48,   # 蓝屏转储可能正在写入
         "what": "系统蓝屏时生成的小型转储文件，只有要分析蓝屏原因时才需要保留。"},
        {"id": "crash", "name": "应用崩溃转储 (CrashDumps)",
         "path": os.path.join(lad, "CrashDumps"), "kind": "clear", "group": "常规清理",
         "level": "ok", "age": 48,   # 崩溃转储可能正在写入
         "what": "程序崩溃时生成的内存转储，只有要追查崩溃原因时才需要保留。"},
        {"id": "wer_all", "name": "Windows 错误报告队列",
         "path": os.path.join(pb, "Microsoft", "Windows", "WER"),
         "kind": "clear", "group": "常规清理", "level": "caution", "age": 48,
         "what": "全机范围的错误报告队列与存档。只影响问题反馈上报，可清理；"
                 "正被占用的会自动跳过。"},
        {"id": "thumb", "name": "缩略图缓存 (Explorer)",
         "path": os.path.join(lad, "Microsoft", "Windows", "Explorer"),
         "kind": "files", "group": "常规清理", "level": "ok",
         "what": "资源管理器为图片/视频生成的缩略图数据库。删除后会自动重建，"
                 "只是第一次浏览大文件夹时会稍慢。"},
        {"id": "inetcache", "name": "IE / 系统网络缓存",
         "path": os.path.join(lad, "Microsoft", "Windows", "INetCache"),
         "kind": "clear", "group": "常规清理", "level": "recommend",
         "what": "系统组件与 IE 内核的网页缓存和临时下载，删除安全。"},
        {"id": "store_cache", "name": "商店应用缓存 (UWP LocalCache)",
         "path": os.path.join(lad, "Packages", "*", "LocalCache"),
         "kind": "glob", "group": "系统缓存", "level": "ok",
         "what": "每个商店/UWP 应用自己的本地缓存。删除后自动重建，不影响应用数据。"},
        {"id": "chrome", "name": "Chrome 缓存",
         "path": os.path.join(lad, "Google", "Chrome", "User Data", "Default", "Cache"),
         "kind": "clear", "group": "浏览器缓存", "level": "ok",
         "what": "Chrome 缓存的网页图片/脚本等。清理后网页首次打开会重新下载变慢；"
                 "不含书签、密码、登录状态。"},
        # Code Cache：Chrome / Edge 的 JS / WASM 编译产物（体积常比 Cache 本身还大）。
        # 老版本只看 Default\Cache 会显示 0 字节，用户以为「浏览器缓存扫不到」。
        {"id": "chrome_code", "name": "Chrome 代码缓存 (Code Cache)",
         "path": os.path.join(lad, "Google", "Chrome", "User Data", "*", "Code Cache"),
         "kind": "glob", "group": "浏览器缓存", "level": "ok",
         "what": "Chrome 缓存的 JavaScript / WebAssembly 编译结果（各配置文件）。"
                 "删除后重开网站会重新编译（首次略慢）；不含书签、密码、登录状态。"},
        {"id": "edge", "name": "Edge 缓存",
         "path": os.path.join(lad, "Microsoft", "Edge", "User Data", "Default", "Cache"),
         "kind": "clear", "group": "浏览器缓存", "level": "ok",
         "what": "Edge 缓存的网页资源。清理后首次打开网页会重新加载；"
                 "不影响收藏夹与登录状态。"},
        {"id": "edge_code", "name": "Edge 代码缓存 (Code Cache)",
         "path": os.path.join(lad, "Microsoft", "Edge", "User Data", "*", "Code Cache"),
         "kind": "glob", "group": "浏览器缓存", "level": "ok",
         "what": "Edge 缓存的 JavaScript / WebAssembly 编译结果（各配置文件）。"
                 "删除后重开网站会重新编译（首次略慢）；不影响收藏夹与登录状态。"},
        {"id": "chrome_gpu", "name": "Chrome GPU 缓存 (GPUCache)",
         "path": os.path.join(lad, "Google", "Chrome", "User Data", "*", "GPUCache"),
         "kind": "glob", "group": "浏览器缓存", "level": "ok",
         "what": "Chrome 的 GPU 着色器缓存。删除后重开网页会重新编译（首次略慢）；"
                 "不影响书签与登录状态。"},
        {"id": "edge_gpu", "name": "Edge GPU 缓存 (GPUCache)",
         "path": os.path.join(lad, "Microsoft", "Edge", "User Data", "*", "GPUCache"),
         "kind": "glob", "group": "浏览器缓存", "level": "ok",
         "what": "Edge 的 GPU 着色器缓存。删除后重开网页会重新编译（首次略慢）；"
                 "不影响收藏夹与登录状态。"},
        {"id": "firefox", "name": "Firefox 缓存",
         "path": os.path.join(lad, "Mozilla", "Firefox", "Profiles", "*", "cache2"),
         "kind": "glob", "group": "浏览器缓存", "level": "ok",
         "what": "Firefox 的网页缓存（各 Profile 下）。清理后首次打开网页变慢；"
                 "不影响书签与登录状态。"},
        {"id": "opera", "name": "Opera 缓存",
         "path": os.path.join(lad, "Opera Software", "Opera Stable", "Cache"),
         "kind": "clear", "group": "浏览器缓存", "level": "ok",
         "what": "Opera 的网页缓存，清理后首次打开网页变慢。"},
        {"id": "brave", "name": "Brave 缓存",
         "path": os.path.join(lad, "BraveSoftware", "Brave-Browser",
                              "User Data", "Default", "Cache"),
         "kind": "clear", "group": "浏览器缓存", "level": "ok",
         "what": "Brave 的网页缓存，清理后首次打开网页变慢。"},
        {"id": "vivaldi", "name": "Vivaldi 缓存",
         "path": os.path.join(lad, "Vivaldi", "User Data", "Default", "Cache"),
         "kind": "clear", "group": "浏览器缓存", "level": "ok",
         "what": "Vivaldi 的网页缓存，清理后首次打开网页变慢。"},
        {"id": "nv_shader", "name": "NVIDIA 着色器缓存 (DXCache/GLCache)",
         "path": os.path.join(lad, "NVIDIA", "*Cache"),
         "kind": "glob", "group": "系统缓存", "level": "ok",
         "what": "N 卡驱动为 DirectX/OpenGL 游戏编译的着色器缓存（DXCache / GLCache）。"
                 "删除后驱动自动重建，只是游戏首次加载会重新编译（略慢一次）；"
                 "不影响驱动与游戏本体，也不会动 AppData\\Roaming 下游戏/"
                 "客户端自己的管线缓存（如 vodka 的 cache）。"},
        {"id": "nv_nvcache", "name": "NVIDIA 驱动缓存 (NV_Cache)",
         "path": os.path.join(pb, "NVIDIA Corporation", "NV_Cache"),
         "kind": "clear", "group": "系统缓存", "level": "ok",
         "what": "NVIDIA 驱动层的着色器/驱动缓存（旧版驱动位置）。删除后自动重建，安全。"},
        # ---- 系统级大块头（空间收益最大的一批）----
        # 休眠文件：不能直接删（系统占用），清理动作是 powercfg /h off —— 由系统
        # 关闭休眠并删掉 hiberfil.sys。需要管理员；清理后可用「恢复休眠」还原。
        {"id": "hiberfil", "name": "休眠文件 (hiberfil.sys)",
         "path": os.path.join(os.path.splitdrive(win)[0] + os.sep, "hiberfil.sys"),
         "kind": "hiber", "group": "系统残留", "level": "caution", "age": 0,
         "what": "系统休眠时用来保存内存内容的文件（大小约内存的 40%）。勾选清理会执行 "
                 "powercfg /h off：关闭休眠并删除该文件（同时关闭「快速启动」）；"
                 "笔记本会失去休眠，合盖睡眠不受影响。清理后可点右上角"
                 "「恢复休眠」重新开启（powercfg /h on）。"},
        {"id": "windows_old", "name": "旧版 Windows 备份 (Windows.old)",
         "path": os.path.join(os.path.splitdrive(win)[0] + os.sep, "Windows.old"),
         "kind": "clear", "group": "系统残留", "level": "caution", "age": 24,
         "what": "系统升级前的旧版本完整备份，通常十几~几十 GB。"
                 "删除后**无法回退到旧版本**；确认新系统稳定再清。"},
        {"id": "win_bt", "name": "升级临时文件 ($WINDOWS.~BT)",
         "path": os.path.splitdrive(win)[0] + os.sep + "$WINDOWS.~BT",
         "kind": "clear", "group": "系统残留", "level": "caution", "age": 24,
         "what": "Windows 大版本升级过程中解包出来的临时安装文件。"
                 "升级完成且稳定后可以删；正在升级时删会中断升级。"},
        {"id": "win_ws", "name": "升级临时文件 ($WINDOWS.~WS)",
         "path": os.path.splitdrive(win)[0] + os.sep + "$WINDOWS.~WS",
         "kind": "clear", "group": "系统残留", "level": "caution", "age": 24,
         "what": "升级安装程序的临时目录，与 $WINDOWS.~BT 同源。"},
        {"id": "delivery_opt", "name": "交付优化缓存 (DeliveryOptimization)",
         "path": os.path.join(win, "SoftwareDistribution", "DeliveryOptimization"),
         "kind": "clear", "group": "系统残留", "level": "recommend",
         "what": "Windows 更新用的 P2P 分发缓存（给别人/从别人传更新包用）。"
                 "删除后系统会按需重建，不影响已安装的更新。"},
        {"id": "panther", "name": "系统安装日志 (Panther)",
         "path": os.path.join(win, "Panther"), "kind": "clear",
         "group": "系统残留", "level": "ok",
         "what": "Windows 安装/升级过程的日志。只在排查安装失败时需要，平时可以清。"},
        {"id": "memory_dmp", "name": "系统内存转储 (MEMORY.DMP)",
         "path": os.path.join(win, "MEMORY.DMP"), "kind": "file",
         "group": "系统残留", "level": "ok", "age": 48,
         "what": "蓝屏时写出的完整内存转储，单个文件通常几百 MB ~ 数 GB。"
                 "只有要分析蓝屏原因时才需要；正在写入时不会删（按 48 小时门槛）。"},
        {"id": "d3dscache", "name": "D3D 着色器缓存 (D3DSCache)",
         "path": os.path.join(lad, "D3DSCache"), "kind": "clear",
         "group": "系统缓存", "level": "ok",
         "what": "Direct3D 应用的着色器缓存，删除后游戏/应用首次加载会重新编译（略慢一次）。"},
        {"id": "webcache", "name": "系统 Web 缓存 (WebCache)",
         "path": os.path.join(lad, "Microsoft", "Windows", "WebCache"), "kind": "clear",
         "group": "系统缓存", "level": "ok",
         "what": "Windows 系统组件 / UWP 的网页与数据库缓存。删除后系统会按需重建；"
                 "正被占用的文件会自动跳过。"},
        # ---- 应用缓存：第三方软件自己建的缓存目录，性质都是「删了会重建」。
        # 只收**明确的缓存子目录**，绝不碰聊天记录/文档/已下载内容所在目录。
        {"id": "wechat_cache", "name": "微信缓存 (FileStorage\\Cache)",
         "path": os.path.join(home, "Documents", "WeChat Files", "*",
                              "FileStorage", "Cache"),
         "kind": "glob", "group": "应用缓存", "level": "ok",
         "what": "微信里预览过的图片/视频/文件的缓存。聊天记录本体不在这里，"
                 "删除后重新点开消息会重新下载。"},
        {"id": "wechat4_cache", "name": "微信 4.x 缓存 (cache)",
         "path": os.path.join(home, "Documents", "xwechat_files", "*", "cache"),
         "kind": "glob", "group": "应用缓存", "level": "ok",
         "what": "新版微信（4.x）的媒体缓存目录。"},
        {"id": "qq_temp", "name": "QQ 临时文件",
         "path": os.path.join(roa, "Tencent", "QQ", "Temp"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "QQ 运行时的临时目录（缩略图、更新包等），可清。"},
        {"id": "office_cache", "name": "Office 文档缓存",
         "path": os.path.join(lad, "Microsoft", "Office", "16.0", "OfficeFileCache"),
         "kind": "clear", "group": "应用缓存", "level": "ok",
         "what": "Office 的本地文档副本缓存（用于同步与恢复）。清理后首次打开略慢。"},
        {"id": "teams_cache", "name": "Teams 缓存",
         "path": os.path.join(lad, "Packages", "MSTeams_*", "LocalCache"),
         "kind": "glob", "group": "应用缓存", "level": "ok",
         "what": "新版 Teams 的本地缓存。删除后需重新登录/加载消息；聊天记录在服务器上不丢。"},
        {"id": "discord_cache", "name": "Discord 图片缓存",
         "path": os.path.join(roa, "discord", "Cache"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "Discord 的图片/表情缓存。"},
        {"id": "discord_gpu", "name": "Discord 渲染缓存 (GPUCache)",
         "path": os.path.join(roa, "discord", "GPUCache"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "Discord 的 GPU 着色器缓存，删除后首次渲染略慢。"},
        {"id": "npm_cache", "name": "npm 缓存",
         "path": os.path.join(lad, "npm-cache"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "npm 下载过的包缓存。清理后重装依赖会重新下载，不影响已装好的项目。"},
        {"id": "pip_cache", "name": "pip 缓存",
         "path": os.path.join(lad, "pip", "Cache"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "pip 下载的 wheel/sdist 缓存。清理后重装包会重新下载。"},
        {"id": "uv_cache", "name": "uv 缓存",
         "path": os.path.join(lad, "uv", "cache"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "Python uv 包管理器的下载缓存。"},
        {"id": "yarn_cache", "name": "Yarn 缓存",
         "path": os.path.join(lad, "Yarn", "Cache"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "Yarn（1.x）的包缓存。"},
        {"id": "pnpm_store", "name": "pnpm 存储",
         "path": os.path.join(lad, "pnpm-store"), "kind": "clear",
         "group": "应用缓存", "level": "caution",
         "what": "pnpm 的内容寻址存储。**已装项目的软链接可能失效** —— "
                 "清理后需要在项目里重新 pnpm install 才能恢复。"},
        {"id": "gradle_cache", "name": "Gradle 缓存",
         "path": os.path.join(home, ".gradle", "caches"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "Gradle 依赖与构建缓存。清理后下次构建会重新下载（较慢），"
                 "但也能修好「构建缓存损坏」这类玄学问题。"},
        {"id": "cargo_cache", "name": "Cargo 下载缓存",
         "path": os.path.join(home, ".cargo", "registry", "cache"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "Rust Cargo 的 crate 下载缓存（不含已编译产物）。"},
        {"id": "adobe_media_cache", "name": "Adobe 媒体缓存",
         "path": os.path.join(lad, "Adobe", "Common", "Media Cache Files"),
         "kind": "clear", "group": "应用缓存", "level": "ok",
         "what": "Premiere / After Effects 的媒体索引缓存。删除后首次打开工程会重建（较慢）。"},
        {"id": "netease_cache", "name": "网易云音乐缓存",
         "path": os.path.join(lad, "Netease", "CloudMusic", "Cache"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "试听与封面缓存（已下载的歌曲不在这里）。"},
        {"id": "steam_htmlcache", "name": "Steam 浏览器缓存 (htmlcache)",
         "path": os.path.join(lad, "Steam", "htmlcache"), "kind": "clear",
         "group": "应用缓存", "level": "ok",
         "what": "Steam 内置浏览器（商店 / 社区页面）的缓存。删除后首次打开商店会重新加载；"
                 "不影响游戏、登录与聊天记录。"},
        # ---- 仅报告：占空间但**不是垃圾**的东西。只统计体积 + 给处理建议，不删除。
        {"id": "esupport", "name": "华硕出厂备份 (C:\\eSupport)",
         "path": os.path.join(os.path.splitdrive(win)[0] + os.sep, "eSupport"),
         "kind": "info", "group": "仅报告", "level": "info",
         "what": "华硕（ASUS）预装的出厂驱动 / 软件 / 镜像备份，通常几 GB。"
                 "不是垃圾，删了无法自动还原；确认不再需要后可自行删除或移走，"
                 "本工具不代删。"},
        {"id": "wps_cloud", "name": "WPS 云盘同步目录 (WPS Cloud Files)",
         "path": os.path.join(home, "WPS Cloud Files"),
         "kind": "info", "group": "仅报告", "level": "info",
         "what": "WPS 云文档的本地同步文件夹 —— 属于你的文档，不是垃圾。"
                 "要腾空间请在 WPS 云盘里取消同步 / 清理云端文件，本工具不代删。"},
        {"id": "workbuddy", "name": "WorkBuddy 本地数据 (.workbuddy)",
         "path": os.path.join(home, ".workbuddy"),
         "kind": "info", "group": "仅报告", "level": "info",
         "what": "WorkBuddy（AI 工作区）的本地数据：运行环境、技能、会话与模型缓存。"
                 "不是垃圾，删除会丢失配置；如需清理请在 WorkBuddy 内处理，"
                 "本工具不代删。"},
    ]
    # 按档位缩放每项的基准阈值，下游（扫描 / 清理）统一读 min_age_hours，
    # 保证「预览的体积」与「实际删掉的东西」是同一套判定。
    try:
        sc = max(0.0, float(age_scale))
    except (TypeError, ValueError):
        sc = 1.0
    for t in out:
        base = t.get("age") or 0
        t["min_age_hours"] = int(round(float(base) * sc))
    # 用户自定义清理项：结构与内置项一致（group=自定义，无年龄阈值）
    for t in custom_junk_load():
        t2 = dict(t)
        t2.setdefault("min_age_hours", 0)
        out.append(t2)
    return out




# 清理项的「文件年龄」阈值
#
# 为什么需要：clean_junk 原先遍历目录下**所有**条目直接删，完全不看文件多新 ——
# 程序刚创建、过几秒才去读的临时文件会被当垃圾清掉（被占用的只是"删失败"计数，
# **不被占用但正要用的就直接没了**，典型表现是某个程序莫名报错）。常见的做法
# 是只清「够旧」的文件，这也正是「时间阈值」这项设置存在的意义。
#
# 基准值（normal 档）取保守的安全阈值；档位只做**整体缩放**，
# 避免 20 个清理项各配一个数字（难维护，用户也看不懂）。
JUNK_AGE_MODES = {"off": 0.0, "normal": 1.0, "strict": 2.0}
JUNK_AGE_DEFAULT = "normal"
JUNK_AGE_LABELS = {
    # 短文案：下拉框限宽 190px，完整含义在 tooltip 里。
    # 2027-01-01 用户反馈：选项后跟的「（推荐）/（更保守）/（谨慎）」算多余的话，去掉。
    "normal": "1 天前",
    "strict": "2 天前",
    "off": "不限年龄",
}


# 功能自检（**只读**）：回答「这个功能在**这台机器**上能不能真正起作用」。
#
# 为什么需要它：用户反馈「有界面但感觉没起作用」。排查后功能都在，问题是
# 用户无法判断「在自己这台机器上是否具备条件」（缺管理员 / 系统版本不支持 /
# 缺命令行工具 / 没有可操作目标 / 需重启才生效）。本函数把这些前提逐项探明，
# 每项给出 state + 一句人话说明 + 解决办法。
#
# 约束（改动前请先读懂）：
#   * **全程只读** —— 不写注册表、不改服务、不创建任何文件；
#   * 单项探测失败只标 unknown，**绝不能让整页崩**（每项都由 `_add` 兜住）；
#   * 耗时的 PowerShell 检查合并成**一次**调用（多个布尔值），不起 N 个进程；
#   * `state` 语义沿用项目约定：读不到 ≠ 不可用（unknown 单独一档）。
FEATURE_STATES = ("ok", "need_admin", "unsupported", "no_cmd",
                  "no_target", "need_reboot", "degraded", "unknown")
_ADMIN_FIX = "右键 WinToolbox → 以管理员身份运行"

# 最低系统要求的显示文案与排序位次（feature_probe 与界面共用一套口径）
MIN_OS_TEXT = {"win7": "Windows 7", "win8": "Windows 8", "win81": "Windows 8.1",
               "win10": "Windows 10", "win10_1903": "Win10 1903+",
               "win10_2004": "Win10 2004+", "win11": "Windows 11"}
_MIN_OS_RANK = {"": 0, "win7": 1, "win8": 2, "win81": 3, "win10": 4,
                "win10_1903": 5, "win10_2004": 6, "win11": 7}
_WIN_VER = {}


def win_version():
    """统一的系统版本判定，全工程唯一入口（带缓存）。

    ⚠️ 不能用 `platform.release()`：Win11 会报成 "10"，靠它区分 10/11 永远失败。
    必须看 build 号：6.1=Win7 / 6.2=Win8 / 6.3=Win8.1 /
    10.0.10240~21999=Win10 / 10.0.22000+=Win11。
    返回 dict（调用方不要改它；缓存里的是同一份数据，这里返回副本）。
    ⚠️ 测试时若 monkeypatch `sys.getwindowsversion` 不生效（缓存已命中），
    先调 `S._WIN_VER.clear()`；或直接 patch `S.win_version`。
    """
    if _WIN_VER:
        return dict(_WIN_VER)
    major = minor = build = 0
    try:
        v = sys.getwindowsversion()
        major, minor, build = int(v.major), int(v.minor), int(v.build)
    except Exception:
        pass
    if major == 6 and minor == 1:
        name, short = "Windows 7", "Win7"
    elif major == 6 and minor == 2:
        name, short = "Windows 8", "Win8"
    elif major == 6 and minor == 3:
        name, short = "Windows 8.1", "Win8.1"
    elif major == 10 and build >= 22000:
        name, short = "Windows 11", "Win11"
    elif major == 10:
        name, short = "Windows 10", "Win10"
    else:
        # 不认识的版本不要瞎猜成 Win10 —— 直接带 build 号，便于排查
        name, short = "Windows", "Windows (build %d)" % build
    label = short if name == "Windows" else "%s (build %d)" % (name, build)
    out = {"major": major, "minor": minor, "build": build,
           "name": name, "short": short,
           "is_win7": short == "Win7", "is_win8": short == "Win8",
           "is_win81": short == "Win8.1", "is_win10": short == "Win10",
           "is_win11": short == "Win11", "label": label}
    _WIN_VER.update(out)
    return dict(out)


def _os_ok(min_os, ver):
    """本机版本是否达到 `min_os`（空串 = 无要求，Win7 起都支持）。"""
    need = _MIN_OS_RANK.get(min_os or "", 0)
    if need <= 0:
        return True
    major = int(ver.get("major") or 0)
    minor = int(ver.get("minor") or 0)
    build = int(ver.get("build") or 0)
    # 允许调用方只传 build（测试 / 外部探测）：按 build 反推主次版本
    if not major and build:
        if build >= 10240:
            major, minor = 10, 0
        elif build >= 9600:
            major, minor = 6, 3
        elif build >= 9200:
            major, minor = 6, 2
        elif build >= 7600:
            major, minor = 6, 1
    # 先按主次版本折成位次，再对 Win10 的两个 build 门槛单独判断
    if major > 10 or (major == 10 and build >= 22000):
        return True                       # Win11 一律达标
    if major == 10:
        if need <= 4:
            return True                   # 只要是 Win10 就满足 win10 及以下
        if need == 5:
            return build >= 18362         # 1903
        if need == 6:
            return build >= 19041         # 2004
        return build >= 22000             # need == 7 → win11（Win10 永远不达标）
    if major == 6:
        cur = {1: 1, 2: 2, 3: 3}.get(minor, 0)
        return cur >= need
    return False


def _feature_ps_flags():
    """一次 PowerShell 调用拿回多个「能不能用」的布尔值。
    """
    script = (
        "$mpc=0; if (Get-Command -Name Get-MpComputerStatus -ErrorAction SilentlyContinue)"
        " { $mpc=1 };"
        "$mp=0; try { $null=Get-MpComputerStatus -ErrorAction Stop; $mp=1 } catch {};"
        "$smc=0; try { $null=Get-CimClass -Namespace root\\wmi "
        "-ClassName MSStorageDriver_FailurePredictStatus -ErrorAction Stop; $smc=1 } catch {};"
        "$sm=0; try { $null=Get-CimInstance -Namespace root\\wmi "
        "-ClassName MSStorageDriver_FailurePredictStatus -ErrorAction Stop; $sm=1 } catch {};"
        "$ax=0; if (Get-Command Get-AppxPackage -ErrorAction SilentlyContinue) { $ax=1 };"
        "$tcp=0; if (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue) { $tcp=1 };"
        "$st=0; if (Get-Command schtasks.exe -ErrorAction SilentlyContinue) { $st=1 };"
        "$sg=0; if (Get-Command Get-ScheduledTask -ErrorAction SilentlyContinue) { $sg=1 };"
        "'WTB|MPC={0}|MP={1}|SMC={2}|SMART={3}|APPX={4}|TCP={5}|SCHT={6}|SCHG={7}'"
        " -f $mpc,$mp,$smc,$sm,$ax,$tcp,$st,$sg"
    )
    rc, out = ps(script, timeout=40)
    m = re.search(r"WTB\|MPC=([01])\|MP=([01])\|SMC=([01])\|SMART=([01])"
                  r"\|APPX=([01])\|TCP=([01])\|SCHT=([01])\|SCHG=([01])", out or "")
    if not m:
        return {k: None for k in _FEATURE_PS_KEYS}
    return {k: (m.group(i + 1) == "1") for i, k in enumerate(_FEATURE_PS_KEYS)}


# `_feature_ps_flags()` 的键顺序（必须与上面 -f 的占位符顺序一致，改一处要改两处）
_FEATURE_PS_KEYS = ("mp_cmd", "mp", "smart_cls", "smart",
                    "appx", "tcp", "schtasks", "get_sched")


def _feature_reg_key_exists(path):
    """读权限下注册表键是否存在（**只读**，不创建）。"""
    if winreg is None:
        return False
    hive, sub = split_hive(path)
    try:
        with winreg.OpenKey(_HIVE_KEYS.get(hive) or winreg.HKEY_CURRENT_USER,
                            sub, 0, winreg.KEY_READ):
            return True
    except OSError:
        return False


def _ecoqos_api_ok():
    """EcoQoS 能力探测：直接问 Windows 能不能给自己的进程设效率模式。

    ⚠️ **不能用「PowerThrottling 注册表键是否存在」判断** —— 那个键只在被组策略
    或第三方软件写过时才存在，干净的 Win10 1709+/Win11 上本来就没有。按它判会
    把「Win11 支持」误报成「系统不支持」（用户实测踩到）。
    权威判据是 SetProcessInformation(ProcessPowerThrottling=4)：内核接受就是支持。

    返回**三态**（探测失败与"能力缺失"必须能分开，否则会把探测异常说成不支持）：
      · True  —— 内核接受，支持 EcoQoS；
      · False —— 系统明确拒绝（API 存在但拒绝这个信息类），属于能力缺失；
      · None  —— 探测本身失败（非 Windows / 加载 kernel32 出错 / 调用抛异常），
                 调用方必须按「读取失败」处理，不能判 unsupported。
    探测完立刻把状态改回 0（默认），不留副作用；失败也不抛异常。
    """
    try:
        if os.name != "nt":
            return None
        _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class _PTS(ctypes.Structure):
            _fields_ = [("Version", ctypes.wintypes.ULONG),
                        ("ControlMask", ctypes.wintypes.ULONG),
                        ("StateMask", ctypes.wintypes.ULONG)]

        st = _PTS()
        st.Version = 1
        st.ControlMask = 0x1        # PROCESS_POWER_THROTTLING_EXECUTION_SPEED
        st.StateMask = 0x1
        _k32.SetProcessInformation.argtypes = [ctypes.wintypes.HANDLE, ctypes.c_int,
                                               ctypes.c_void_p, ctypes.wintypes.DWORD]
        _k32.SetProcessInformation.restype = ctypes.wintypes.BOOL
        h = _k32.GetCurrentProcess()
        ok = bool(_k32.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st)))
        if ok:
            st.StateMask = 0        # 立刻恢复默认，别把当前进程留在限速态
            _k32.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st))
        return ok
    except Exception:
        # 抛异常 = 探测没做成（缺 kernel32 / 参数结构不兼容 / ctypes 出错），
        # 不能当成「内核拒绝」，所以给 None 而不是 False。
        return None


def _feature_uninstall_readable():
    """三个卸载注册表根里**任意一个**能读就算可用（安装监视依赖它）。"""
    if winreg is None:
        return False
    for hive, sub, flag in UNINSTALL_ROOTS:
        root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | flag):
                return True
        except OSError:
            continue
    return False


def _feature_json_probe(path, expect):
    """只读探测一个 JSON 记录文件的状态 → `(state, data, err)`。

    `state` 三态（必须分开，否则「读不到」会被说成「还没有记录」）：
      · "missing" —— 文件确实不存在 = 功能上还没有记录，属 no_target；
      · "ok"      —— 读到且类型正确；
      · "bad"     —— 文件**在**但读不出来 / 解析失败 / 类型不对 = 探测失败 → unknown。

    ⚠️ 不能直接看 `journal_load()` / `_gpu_backup_load()` 的返回值：这两个函数
    内部把异常吞成默认值（[] / {}），于是「读失败」和「还没有记录」完全一样，
    功能自检里会把权限问题误报成「没有可还原的对象」。
    """
    try:
        os.stat(path)
    except FileNotFoundError:
        return "missing", None, ""
    except OSError as e:
        return "bad", None, (str(e).strip()[:90] or "无法访问该文件")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        return "bad", None, (str(e).strip()[:90] or "解析失败")
    if not isinstance(data, expect):
        return "bad", None, "记录格式不正确"
    return "ok", data, ""


def _feature_drive_enum():
    """独立判一次「固定磁盘枚举」→ `(ok, roots, err)`。

    ⚠️ 不能只看 `list_drives()` 是否为空：它内部把异常吞成 []，于是「枚举失败」
    和「真没有固定盘」返回值一模一样，按它判会把探测失败误标成 no_target。
    这里直接问 GetLogicalDrives（不依赖 Windows 搜索索引，也不碰卷标/容量）。
    """
    if os.name != "nt":
        return False, [], "非 Windows 环境"
    try:
        mask = int(ctypes.windll.kernel32.GetLogicalDrives())
    except Exception as e:
        return False, [], (str(e).strip()[:90] or "GetLogicalDrives 调用失败")
    if not mask:
        return False, [], "GetLogicalDrives 返回 0（无可用盘符）"
    roots = []
    for i in range(26):
        if not (mask & (1 << i)):
            continue
        root = "%s:\\" % chr(ord("A") + i)
        try:
            if ctypes.windll.kernel32.GetDriveTypeW(root) != _DRIVE_FIXED:
                continue
        except Exception:
            continue
        roots.append(root)
    return True, roots, ""


def _feature_junk_hits():
    """垃圾清理目标里「本机真实存在」的项数 / 总数（复用 junk_targets，不重写路径）。"""
    targets = junk_targets()
    hits = 0
    for t in targets:
        p = t.get("path") or ""
        if not p:
            continue
        if "*" in p or "?" in p:
            if glob.glob(p):
                hits += 1
        elif os.path.isdir(p):
            hits += 1
    return hits, len(targets)


def _feature_power_plans():
    """`powercfg /list` 是否可执行 + 计划清单（一次进程，两个功能共用）。"""
    rc, out = run(["powercfg", "/list"], timeout=30)
    act = _active_scheme().lower()
    plans = []
    for line in (out or "").splitlines():
        m = re.search(r"([0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})"
                      r"\s+(?:\((.+?)\))?", line)
        if not m:
            continue
        guid = m.group(1)
        plans.append({"guid": guid, "name": (m.group(2) or "").strip(),
                      "active": (guid.lower() == act) if act else ("*" in line)})
    return rc == 0, plans


def _feature_custom_plans(plans):
    """非系统自带、且不是当前生效的计划（这些才允许删）。"""
    builtin = {str(g).lower() for _lbl, g in POWER_TEMPLATES.values()}
    return [p for p in plans
            if (p.get("guid") or "").lower() not in builtin and not p.get("active")]


_FEATURE_PROBE_CACHE = os.path.join(DATA, "feature_probe_cache.json")
_FEATURE_PROBE_TTL = 6 * 3600.0


def feature_probe(force=False):
    """逐项探测本机功能可用性。返回 `[{group, name, state, note, fix}]`。

    `force=False` 时优先用 6 小时内的缓存：概览页后台只想要健康度汇总，
    不必每次启动都重新起 PowerShell / powercfg / pnputil（约 4 秒）。
    「功能自检」页手动点重新检测时传 `force=True` 重扫。
    """
    if not force:
        try:
            with open(_FEATURE_PROBE_CACHE, "r", encoding="utf-8") as f:
                c = json.load(f) or {}
            if time.time() - float(c.get("ts") or 0) < _FEATURE_PROBE_TTL:
                rows = c.get("rows")
                if isinstance(rows, list) and rows:
                    return rows
        except Exception:
            pass
    admin = is_admin()
    ver = win_version()
    # 三件较慢的事并行：PowerShell 合并探测 / powercfg / pnputil。
    # 串行最多能到 4~5 秒，并行后通常 2 秒内（目标 <3 秒）。
    box = {}
    threads = []

    def _w_ps():
        box["ps"] = _feature_ps_flags()

    def _w_pwr():
        box["pwr"] = _feature_power_plans()

    def _w_pnp():
        try:
            box["pnp"] = run(["pnputil", "/?"], timeout=15)[0] == 0
        except Exception:
            box["pnp"] = False

    for fn in (_w_ps, _w_pwr, _w_pnp):
        t = threading.Thread(target=fn, daemon=True)
        threads.append(t)
        t.start()
    for t in threads:
        t.join(timeout=45)

    psf = box.get("ps") or {k: None for k in _FEATURE_PS_KEYS}
    pc_ok, plans = box.get("pwr") or (False, [])
    pnp_ok = bool(box.get("pnp"))
    custom_plans = _feature_custom_plans(plans)
    has_powercfg = shutil.which("powercfg") is not None

    # 软件清单与磁盘清单都是**本地读**，很快；只读一次给多个项复用。
    try:
        apps = list_software() or []
    except Exception:
        apps = []
    n_uninstall = sum(1 for x in apps if str(x.get("uninstall") or "").strip())
    n_quiet = sum(1 for x in apps if str(x.get("quiet") or "").strip())
    # 卸载项计数为 0 有两种成因：真没装软件，或卸载注册表读不到。先独立判可读性，
    # 否则「读不到」会被说成「注册表里没有带卸载命令的程序」。
    try:
        uninstall_ok = bool(_feature_uninstall_readable())
    except Exception:
        uninstall_ok = None           # 探测本身失败 → unknown
    # 磁盘：先独立探一次枚举能力，再看 list_drives() 的结果（它内部吞异常）
    drive_ok, drive_roots, drive_err = _feature_drive_enum()
    try:
        drives = list_drives() or []
    except Exception as e:
        drives = []
        drive_ok = False
        drive_err = (str(e).strip()[:90] or "磁盘枚举失败")
    readable_drives = [d for d in drives
                       if d.get("root") and os.access(d["root"], os.R_OK)]
    # ⚠️ junk_targets() 抛异常时必须兜住：不兜会直接掀翻 feature_probe，
    # 整个自检页崩掉（违反模块头「绝不能让整页崩」）。
    try:
        junk_hits, junk_total = _feature_junk_hits()
        junk_err = ""
    except Exception as e:
        junk_hits, junk_total = 0, 0
        junk_err = (str(e).strip()[:90] or "未知原因")

    out = []

    def _add(group, name, fn, min_os="", fallback="", gate="unsupported"):
        """单项兜底：先过版本门槛，再跑真实探测；任何异常都退化成 unknown。
            回退必须真能跑通，否则等于虚标可用（重启显卡曾误用此档，已改 unsupported）；
          · None — 不在这里判版本，由 fn 自己按 ver 决定。

        """
        if min_os and gate and not _os_ok(min_os, ver):
            if gate == "no_target":
                state = "no_target"
                note = "本机 %s 没有商店预装应用，无需卸载" % ver["short"]
            elif gate == "degraded":
                state = "degraded"
                note = "%s 上走替代方案（功能弱于完整实现）" % ver["short"]
            else:
                state = "unsupported"
                note = "需要 %s，本机是 %s" % (
                    MIN_OS_TEXT.get(min_os, min_os), ver["short"])
            out.append({"group": group, "name": name, "state": state,
                        "note": note, "fix": fallback or "", "min_os": min_os,
                        "fallback": fallback or ""})
            return
        try:
            state, note, fix = fn()
        except Exception as e:
            state, note, fix = ("unknown",
                                "探测失败：%s" % (str(e).strip()[:90] or "未知原因"), "")
        if state not in FEATURE_STATES:
            state = "unknown"
        out.append({"group": group, "name": name, "state": state,
                    "note": note or "", "fix": fix or "", "min_os": min_os,
                    "fallback": fallback or ""})

    def _admin_ok(ok_note, admin_note="需要管理员权限才能写入系统设置"):
        if admin:
            return "ok", ok_note, ""
        return "need_admin", admin_note, _ADMIN_FIX

    # ---------------- 系统优化 ----------------
    def _pause_update():
        # ⚠️ 键存在性 ≠ 版本支持：HKLM\...\WindowsUpdate\UX\Settings 只在「设置过
        # 暂停」之后才会被写出来，干净的 Win11 上同样没有这个键 —— 按它判会把新系统
        # 误报成「系统版本较旧」（跟 EcoQoS 同一个坑）。版本门槛用 build：
        # 暂停更新是 Win10 1903 (18362) 起的能力。
        ver = win_version()
        if (ver.get("build") or 0) < 18362:
            return ("unsupported",
                    "暂停更新需要 Win10 1903 (build 18362) 及以上，本机是 %s"
                    % ver.get("short", "?"),
                    "Win7/8.1 改用「服务」页：停止 Windows Update 服务 + 启动类型改禁用")
        return _admin_ok("可写入更新暂停设置（挂起到 2099，不禁用服务）",
                         "暂停更新要改 HKLM 下的更新设置")

    def _defender_full_off():
        if not admin:
            return ("need_admin",
                    "全关闭 Defender 需要管理员权限（8 个服务/驱动 + 4 个计划任务）",
                    _ADMIN_FIX)
        if psf["mp"] is True:
            return ("ok", "可读取 Defender 状态，具备执行全关闭的前提", "")
        if psf["mp"] is None or psf["mp_cmd"] is None:
            return ("unknown", "PowerShell 探测失败，无法确认 Defender 状态",
                    "点「重新检测」重试")
        # ⚠️ 「读不到状态」和「本机没有这个模块」是两件事，必须分开判：
        #   · mp_cmd=True 而 mp=False → 命令在、取值被拒（篡改防护/第三方杀软/被限制）
        #     = **探测失败**（unknown），不能断言系统不支持。
        if psf["mp_cmd"] is False:
            return ("unsupported",
                    "本机没有 Get-MpComputerStatus（Defender 模块缺失，"
                    "常见于第三方杀软替换或精简系统）",
                    "Win7/8/8.1 只有 SecurityHealthService，可在「系统服务」页禁用")
        return ("unknown",
                "Get-MpComputerStatus 存在但取不到状态（篡改防护开启、第三方杀软接管，"
                "或 PowerShell 探测被限制）",
                "先关闭第三方杀软/篡改防护，再点「重新检测」")

    def _ecoqos():
        # ⚠️ 判据顺序（踩过的坑写在注释里）：
        #   1) 版本：EcoQoS 是 Win10 1709 (build 16299) 起的能力，更早的系统真没有；
        #   2) 策略：PowerThrottlingOff=1 表示**已被全局关闭**（不是"不支持"）；
        #      **不能拿 PowerThrottling 键是否存在当判据**：干净系统上那个键根本不存在，
        #      按它判会把 Win11 误报成「不支持」（用户实测踩到）。
        ver = win_version()
        if (ver.get("build") or 0) < 16299:
            return ("unsupported",
                    "EcoQoS 需要 Win10 1709 (build 16299) 及以上，本机是 %s"
                    % ver.get("short", "?"),
                    "用「CPU 调试」页的优先级/亲和性达到类似效果")
        off = None
        try:
            if winreg is not None:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                    r"SYSTEM\CurrentControlSet\Control\Power\PowerThrottling",
                                    0, winreg.KEY_READ) as _k:
                    off = winreg.QueryValueEx(_k, "PowerThrottlingOff")[0]
        except OSError:
            off = None                    # 键/值不存在 = 默认未配置（不是不支持）
        if off == 1:
            return ("ok", "效率模式已被全局关闭（PowerThrottlingOff=1）",
                    "想恢复的话点「恢复全局节流」")
        api_ok = _ecoqos_api_ok()
        if api_ok is None:
            # 探测本身没做成（加载 kernel32 失败 / ctypes 异常）→ 只能算读取失败。
            return ("unknown", "EcoQoS 能力探测没有完成（SetProcessInformation 调用异常）",
                    "点「重新检测」重试")
        if api_ok is False:
            return ("unsupported",
                    "本机内核拒绝 ProcessPowerThrottling（SetProcessInformation 失败）",
                    "用「CPU 调试」页的优先级/亲和性达到类似效果")
        if not admin:
            return ("need_admin", "系统支持 EcoQoS；关闭全局效率模式要写 HKLM 电源设置",
                    _ADMIN_FIX)
        return ("ok", "系统支持 EcoQoS；写入 PowerThrottlingOff=1 后需重启才全局生效",
                "重启电脑后生效")

    def _optimize_rules():
        return _admin_ok("优化规则可写入 HKLM 服务/策略等系统位置",
                         "应用优化规则要写 HKLM 服务/策略等系统位置")

    def _optimize_undo():
        if journal_state == "bad":
            # 记录文件在但读不出来 ≠ 没有记录：只能算探测失败。
            return ("unknown",
                    "读取优化记录失败：%s" % (journal_err or "未知原因"),
                    "以管理员身份运行后，点「重新检测」重试")
        if not journal:
            return ("no_target", "还没有可撤销的优化记录",
                    "先在「系统优化」里应用一次优化")
        if not admin:
            return ("need_admin", "有 %d 条可撤销记录，但还原要写注册表" % len(journal),
                    _ADMIN_FIX)
        return ("ok", "有 %d 条可撤销的优化记录" % len(journal), "")

    # ⚠️ journal_load() 把异常吞成 []，没法区分「读失败」与「还没有记录」，
    # 所以先用 _feature_json_probe 独立探一次文件状态，再照旧拿数据给功能层复用。
    journal_state, _j_data, journal_err = _feature_json_probe(JOURNAL, list)
    try:
        journal = journal_load() or []
    except Exception as e:
        journal, journal_state = [], "bad"
        journal_err = (str(e).strip()[:90] or "读取失败")

    _add("系统优化", "暂停更新", _pause_update,
         min_os="win10_1903",
         fallback="Win7/8/8.1 用「停止 Windows Update 服务 + 禁用启动类型」")
    _add("系统优化", "全关闭 Defender", _defender_full_off, min_os="win10",
         fallback="Win7/8/8.1 只有 SecurityHealthService，可在「系统服务」页禁用")
    _add("系统优化", "关闭效率模式", _ecoqos, min_os="win10",
         fallback="Win7/8/8.1 无 EcoQoS，用「CPU 调试」页的优先级/亲和性达到类似效果")
    _add("系统优化", "应用优化规则", _optimize_rules)
    _add("系统优化", "撤销上次优化", _optimize_undo)

    # ---------------- 电源管理 ----------------
    def _switch_plan():
        if not has_powercfg:
            return ("no_cmd", "找不到 powercfg.exe", "检查系统目录是否完整")
        if not pc_ok:
            # ⚠️ `powercfg /list` 在正常 Windows 上必然成功，且**不需要管理员**。它失败
            # 只可能是探测本身出了问题（被安全软件拦、超时、环境异常），
            # 而不是「系统不支持切换电源计划」—— 那是两回事，不能标 unsupported。
            return ("unknown",
                    "powercfg /list 没有返回结果（可能被安全软件拦截或超时）",
                    "点「重新检测」重试；仍失败可手动跑 powercfg /list 确认")
        return ("ok", "powercfg 可用，本机有 %d 个电源计划" % len(plans), "")

    def _import_pow():
        if not has_powercfg:
            return ("no_cmd", "找不到 powercfg.exe", "检查系统目录是否完整")
        # ⚠️ 非管理员下 powercfg -import 会**谎报成功**（返回 0 并打印 GUID）。
        if not admin:
            return ("need_admin",
                    "非管理员时 powercfg -import 会谎报成功（实际没导入）",
                    _ADMIN_FIX)
        return ("ok", "可导入 .pow 并回读验证", "")

    def _delete_plan():
        # ⚠️ 顺序不能反：`powercfg /list` 失败时 plans=[] → custom_plans=[]，如果先判
        # 「没有自建计划」就会把**探测失败**说成「本机只有系统自带计划」（同 _switch_plan）。
        if not has_powercfg:
            return ("no_cmd", "找不到 powercfg.exe", "检查系统目录是否完整")
        if not pc_ok:
            return ("unknown",
                    "powercfg /list 没有返回结果（可能被安全软件拦截或超时）",
                    "点「重新检测」重试；仍失败可手动跑 powercfg /list 确认")
        if not admin:
            return ("need_admin", "删除电源计划要写系统电源设置", _ADMIN_FIX)
        if custom_plans:
            return ("ok", "有 %d 个可删除的自建计划" % len(custom_plans), "")
        return ("no_target", "本机只有系统自带计划，没有可删的自建计划",
                "先导入或复制一个电源计划")

    def _epp():
        return _admin_ok("EPP 隐藏设置可写入 HKLM 电源设置",
                         "调整 EPP 要写 HKLM 电源设置")

    _add("电源管理", "切换电源计划", _switch_plan)
    _add("电源管理", "导入 .pow 计划", _import_pow)
    _add("电源管理", "删除电源计划", _delete_plan)
    _add("电源管理", "EPP 隐藏设置", _epp)

    # ---------------- 显卡伪装 ----------------
    has_pnputil = shutil.which("pnputil") is not None

    def _gpu_rename():
        if not has_pnputil:
            return ("no_cmd", "找不到 pnputil.exe", "检查系统目录是否完整")
        # ⚠️ 光有 pnputil + 管理员还不够：本机可能**枚举不到任何显示适配器**
        # （虚拟机纯软件渲染、远程桌面会话、独显/集显都被禁用）。那种情况功能本身
        # 没坏，只是没有可改名对象 → no_target，不能让用户点进去发现列表是空的。
        # 复用显卡页同一个枚举函数（gpu_adapters），不另写 WMI 查询。
        if winreg is None:
            return ("unknown", "当前环境无法读取注册表，无法枚举显示适配器",
                    "点「重新检测」重试")
        try:
            adapters = gpu_adapters() or []
        except Exception as e:
            return ("unknown",
                    "枚举显示适配器失败：%s" % (str(e).strip()[:90] or "未知原因"),
                    "点「重新检测」重试")
        if not adapters:
            return ("no_target", "本机没有枚举到可改名的显示适配器",
                    "独显/集显都被禁用或当前是远程会话时会出现这种情况")
        return _admin_ok("可改写显卡显示名（写 Enum 设备实例 + 类键）",
                         "改写显卡名称要写 HKLM 设备枚举键")

    def _gpu_restart():
        if not has_pnputil:
            return ("no_cmd", "找不到 pnputil.exe", "检查系统目录是否完整")
        # 与 _gpu_rename 同上：没有可操作的适配器时是 no_target，不是「不支持」。
        if winreg is None:
            return ("unknown", "当前环境无法读取注册表，无法枚举显示适配器",
                    "点「重新检测」重试")
        try:
            adapters = gpu_adapters() or []
        except Exception as e:
            return ("unknown",
                    "枚举显示适配器失败：%s" % (str(e).strip()[:90] or "未知原因"),
                    "点「重新检测」重试")
        if not adapters:
            return ("no_target", "本机没有枚举到显示适配器，没有可重启的设备",
                    "独显/集显都被禁用或当前是远程会话时会出现这种情况")
        if not admin:
            return ("need_admin", "重启显示设备需要管理员权限", _ADMIN_FIX)
        # ⚠️ 不再标 degraded：微软文档里 /restart-device、/disable-device、
        # 系统上「禁用→启用」这条替代路径根本不存在，标 degraded 等于虚标可用。
        if _os_ok("win10_2004", ver):
            return ("ok", "pnputil /restart-device 可用，可重启所选显示设备", "")
        return ("unsupported",
                "%s 的 pnputil 不支持 /restart-device 与 /disable-device"
                "（Win10 2004 起才有），只能到设备管理器手动禁用/启用显示适配器"
                % ver["short"],
                "设备管理器 → 显示适配器 → 右键禁用 → 再右键启用")

    def _gpu_restore():
        if gpu_backup_state == "bad":
            # 备份文件在但读不出来 ≠ 没有备份：只能算探测失败。
            return ("unknown",
                    "读取显卡改名备份失败：%s" % (gpu_backup_err or "未知原因"),
                    "点「重新检测」重试")
        if not gpu_backup:
            return ("no_target", "还没有改名备份，无法还原", "先执行一次显卡改名")
        if not admin:
            return ("need_admin", "有改名备份，但还原要写注册表", _ADMIN_FIX)
        return ("ok", "有改名备份，可还原原名", "")

    # ⚠️ _gpu_backup_load() 同样把异常吞成 {}，分不清「没有备份」与「读不到备份」，
    # 所以先用 _feature_json_probe 独立判一次文件状态。
    gpu_backup_state, _gb_data, gpu_backup_err = _feature_json_probe(
        _GPU_BACKUP_FILE, dict)
    try:
        gpu_backup = _gpu_backup_load() or {}
    except Exception as e:
        gpu_backup, gpu_backup_state = {}, "bad"
        gpu_backup_err = (str(e).strip()[:90] or "读取失败")
    if gpu_backup_state == "ok" and not isinstance(gpu_backup, dict):
        gpu_backup_state, gpu_backup_err = "bad", "备份格式不正确"

    _add("显卡伪装", "改写显卡名称", _gpu_rename)
    # 版本不够就是真不支持（三个开关都是 Win10 2004 起），不再走 degraded
    _add("显卡伪装", "重启显卡设备", _gpu_restart, min_os="win10_2004",
         fallback="设备管理器 → 显示适配器 → 右键禁用 → 再右键启用")
    _add("显卡伪装", "还原原名", _gpu_restore)

    # ---------------- 软件管理 ----------------
    # ⚠️ 计数为 0 不等于「本机没装带卸载命令的程序」：卸载注册表读不到时 apps 也是空，
    # 那样会把权限问题误报成 no_target。先按可读性分一次流。
    _UNIN_FIX = "以管理员身份运行后，点「重新检测」重试"

    def _uninstall_app():
        if uninstall_ok is None:
            return ("unknown", "探测卸载注册表时出错", "点「重新检测」重试")
        if not uninstall_ok:
            return ("unknown", "读不到卸载注册表键（可能是权限或安全软件限制）", _UNIN_FIX)
        if n_uninstall > 0:
            return ("ok", "有 %d 个程序带卸载命令，可执行卸载" % n_uninstall, "")
        return ("no_target", "注册表里没有带卸载命令的程序", "")

    def _silent_uninstall():
        if uninstall_ok is None:
            return ("unknown", "探测卸载注册表时出错", "点「重新检测」重试")
        if not uninstall_ok:
            return ("unknown", "读不到卸载注册表键（可能是权限或安全软件限制）", _UNIN_FIX)
        if n_quiet > 0:
            return ("ok", "有 %d 个程序支持静默卸载" % n_quiet, "")
        return ("no_target",
                "没有程序提供 QuietUninstallString，会自动退回交互式卸载", "")

    def _uninstall_uwp():
        if psf["appx"] is None:
            return ("unknown", "PowerShell 探测失败，无法确认预装应用清单",
                    "点「重新检测」重试")
        if psf["appx"]:
            return ("ok", "Get-AppxPackage 可用，可枚举/卸载预装应用", "")
        return ("no_cmd", "PowerShell 里没有 Get-AppxPackage（可能是精简系统）",
                "安装 Appx 模块或用完整版 Windows")

    def _install_monitor():
        if _feature_uninstall_readable():
            return ("ok", "可读取卸载注册表键，能记录安装前后的变化", "")
        # 卸载注册表根在正常 Windows 上必然存在，读不到只可能是权限/安全软件限制
        # —— 探测失败（unknown），不是「系统不支持安装监视」。
        return ("unknown", "读不到卸载注册表键（可能是权限或安全软件限制）",
                "以管理员身份运行后，点「重新检测」重试")

    _add("软件管理", "卸载软件", _uninstall_app)
    _add("软件管理", "静默卸载", _silent_uninstall)
    _add("软件管理", "卸载预装应用", _uninstall_uwp, min_os="win10",
         fallback="Win7/8/8.1 没有商店应用概念，此系统无需卸载预装应用",
         gate="no_target")
    _add("软件管理", "安装监视", _install_monitor)

    # ---------------- 启动与服务 ----------------
    def _startup_toggle():
        return _admin_ok("可写 StartupApproved 标志来启停启动项",
                         "启停启动项要写 StartupApproved 注册表键")

    def _service_toggle():
        return _admin_ok("可通过 SCM 启停系统服务",
                         "启停系统服务需要服务控制管理器写权限")

    def _task_manage():
        has_schtasks = (shutil.which("schtasks") is not None
                        or psf["schtasks"] is True)
        if has_schtasks:
            return ("ok", "schtasks 可用（本工具实际走 PowerShell ScheduledTasks cmdlet）",
                    "")
        if psf["get_sched"]:
            return ("ok", "schtasks 被拦截，但可改用 PowerShell ScheduledTasks cmdlet", "")
        if psf["schtasks"] is None:
            return ("unknown", "PowerShell 探测失败，无法确认计划任务命令",
                    "点「重新检测」重试")
        return ("no_cmd", "schtasks.exe 与 ScheduledTasks 模块都不可用",
                "检查安全软件是否拦截了计划任务命令")

    _add("启动与服务", "启停启动项", _startup_toggle)
    _add("启动与服务", "启停系统服务", _service_toggle)
    _add("启动与服务", "管理计划任务", _task_manage)

    # ---------------- 网络修复 ----------------
    def _net_diagnose():
        if shutil.which("netsh") is not None:
            return ("ok", "netsh 可用，可执行网络诊断", "")
        return ("no_cmd", "找不到 netsh.exe", "检查系统目录是否完整")

    def _net_repair():
        # 修复动作本身就是调 netsh 做 Winsock/TCP-IP 重置，命令不存在则整项不可用。
        if shutil.which("netsh") is None:
            return ("no_cmd", "找不到 netsh.exe", "检查系统目录是否完整")
        return _admin_ok("可执行 Winsock/TCP/IP 重置",
                         "网络修复要改系统网络配置，需要管理员权限")

    _add("网络修复", "网络诊断", _net_diagnose)
    _add("网络修复", "执行网络修复", _net_repair)

    # ---------------- DNS 检测 ----------------
    def _dns_ping():
        if shutil.which("ping") is not None:
            return ("ok", "ping.exe 可用，可做 Ping 测速与解析测试", "")
        return ("no_cmd", "找不到 ping.exe", "检查系统目录是否完整")

    _add("DNS 检测", "Ping 测速 / 解析", _dns_ping)

    # ---------------- 端口与连接 ----------------
    def _ports():
        has_netstat = shutil.which("netstat") is not None
        if psf["tcp"]:
            return ("ok", "Get-NetTCPConnection 可用，可查看端口占用", "")
        # Win7 没有 NetTCPIP 模块；只要 netstat 在，端口页就还能用（字段略少）。
        if has_netstat:
            return ("degraded",
                    "%s 无 Get-NetTCPConnection，已回退 netstat -ano 解析（状态/地址字段略少）"
                    % ver["short"], "")
        if psf["tcp"] is None:
            return ("unknown", "PowerShell 探测失败，无法确认端口查询能力",
                    "点「重新检测」重试")
        return ("no_cmd", "Get-NetTCPConnection 与 netstat 都不可用",
                "检查系统目录是否完整")

    # 版本门槛同样由 fn 自己判：Win7 没有 NetTCPIP 模块，走 netstat 回退
    _add("端口与连接", "查看端口占用", _ports, min_os="win8",
         fallback="Win7 自动回退 netstat -ano 解析（状态/地址字段略少）",
         gate="degraded")

    # ---------------- 垃圾清理 ----------------
    def _junk_scan():
        if junk_err:
            # junk_targets() 出错 = 探测失败；这里必须自己兜住，
            # 否则异常会掀翻整个 feature_probe（自检页整页崩）。
            return ("unknown", "统计清理目标时出错：%s" % junk_err,
                    "点「重新检测」重试")
        if junk_total and junk_hits * 2 >= junk_total:
            return ("ok", "%d/%d 类清理目标在本机存在，可扫描" % (junk_hits, junk_total), "")
        if junk_hits == 0:
            return ("no_target", "本机没有找到任何可清理的目标目录", "")
        # 目标凑不够一半：功能本身能用，只是扫出来的结果偏少 → 降级可用，
        # 不是 no_target（no_target 只留给「一个可清理对象都没有」）。
        return ("degraded",
                "只有 %d/%d 类目标存在，扫描结果会偏少" % (junk_hits, junk_total),
                "正常使用一段时间产生缓存后再试")

    def _junk_clean():
        return _admin_ok("可清理垃圾（部分系统目录已具备写权限）",
                         "部分系统目录需要提权，否则只能清理一部分")

    _add("垃圾清理", "扫描垃圾（44 类目标）", _junk_scan)
    _add("垃圾清理", "清理垃圾", _junk_clean)

    # ---------------- 磁盘工具 ----------------
    def _disk_scan():
        # ⚠️ list_drives() 内部把异常吞成 []，直接判「空=没有固定盘」会把枚举失败
        # 说成 no_target。所以靠独立探到的 drive_ok 分流。
        if not drive_ok:
            return ("unknown",
                    "枚举固定磁盘失败：%s" % (drive_err or "未知原因"),
                    "点「重新检测」重试")
        if readable_drives:
            return ("ok", "有 %d 个固定磁盘可读，可做重复文件/空文件夹扫描"
                    % len(readable_drives), "")
        if not drive_roots:
            return ("no_target", "本机没有固定磁盘", "插入/挂载一块固定磁盘后再试")
        return ("no_target", "没有可读的固定磁盘", "检查磁盘是否被占用或权限受限")

    def _disk_smart_health():
        if not admin:
            return ("need_admin", "读取 SMART 计数器需要管理员权限", _ADMIN_FIX)
        if psf["smart"] is None or psf["smart_cls"] is None:
            return ("unknown", "PowerShell 探测失败，无法确认 SMART 能力",
                    "点「重新检测」重试")
        if psf["smart"]:
            return ("ok", "WMI 可读到磁盘故障预测状态", "")
        # ⚠️ 「类不存在」和「类在但取值失败」要分开：前者是能力缺失（纯 NVMe 常见），
        # 后者只是查询被限制（可能是 WMI 损坏/权限），不能判 unsupported。
        if psf["smart_cls"] is False:
            return ("unsupported",
                    "本机 WMI 没有 MSStorageDriver_FailurePredictStatus 类"
                    "（纯 NVMe / 部分 SATA 驱动不上报此计数器）",
                    "可用「磁盘工具」里的 Get-StorageReliabilityCounter 读数代替")
        return ("unknown",
                "该类存在但取不到 SMART 数据（WMI 查询被限制或驱动未上报）",
                "点「重新检测」重试；仍失败可用 Get-StorageReliabilityCounter 查看")

    _add("磁盘工具", "重复文件 / 空文件夹扫描", _disk_scan)
    _add("磁盘工具", "磁盘 SMART 健康", _disk_smart_health)

    # ---------------- 注册表清理 ----------------
    def _reg_scan():
        if _feature_reg_key_exists(r"HKLM\SOFTWARE") and \
                _feature_reg_key_exists(r"HKCU\Software"):
            return ("ok", "注册表可读，可扫描无效项", "")
        # ⚠️ HKLM\SOFTWARE 与 HKCU\Software 在任何 Windows 上都存在，读不到只可能是
        # 权限/沙箱/安全软件限制 —— 属**探测失败**，不是「系统不支持扫描注册表」。
        return ("unknown", "读不到注册表主键（可能是权限或安全软件限制）",
                "以管理员身份运行后重试")

    def _reg_backup_restore():
        return _admin_ok("可导出 .reg 备份并还原",
                         "清理/备份/还原注册表需要管理员权限")

    _add("注册表清理", "扫描无效项", _reg_scan)
    _add("注册表清理", "清理 / 备份 / 还原", _reg_backup_restore)

    # ---------------- 系统组件 ----------------
    def _driver_enum():
        if pnp_ok:
            return ("ok", "pnputil /enum-drivers 可用，可枚举驱动包", "")
        # ⚠️ no_cmd 只能由「文件根本不存在」推出（shutil.which 是硬事实）；
        # `pnputil /?` 跑失败（返回非 0 / 超时 / 被拦）属于探测失败 → unknown。
        if not has_pnputil:
            return ("no_cmd", "找不到 pnputil.exe", "检查系统目录是否完整")
        return ("unknown", "pnputil 存在但执行失败（可能被安全软件拦截或超时）",
                "点「重新检测」重试")

    def _winsxs_clean():
        has_dism = (shutil.which("DISM.exe") is not None
                    or shutil.which("dism") is not None)
        if not has_dism:
            return ("no_cmd", "找不到 DISM.exe", "检查系统目录是否完整")
        return _admin_ok("DISM 可用，可清理 WinSxS 组件",
                         "组件清理需要管理员权限")

    _add("系统组件", "驱动包枚举", _driver_enum)
    _add("系统组件", "组件清理 (WinSxS)", _winsxs_clean, min_os="win8",
         fallback="Win7 用 cleanmgr /sageset 清理系统文件")

    # ---------------- 高级启动 ----------------
    def _advanced_boot():
        if shutil.which("bcdedit") is None:
            return ("no_cmd", "找不到 bcdedit.exe", "检查系统目录是否完整")
        # bcdedit 无权限时会明确拒绝，所以这里把管理员作为硬前提。
        return _admin_ok("bcdedit 可用，可安排重启进入高级启动",
                         "修改启动配置需要管理员权限")

    _add("高级启动", "重启进入高级启动", _advanced_boot, min_os="win8",
         fallback="Win7 只支持 bcdedit 基础操作，没有恢复环境菜单")

    # ---------------- 其它 ----------------
    def _bsod_analyze():
        d = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Minidump")
        try:
            dumps = [f for f in os.listdir(d) if f.lower().endswith(".dmp")]
        except (FileNotFoundError, NotADirectoryError):
            dumps = []                    # 目录/文件都不存在 = 真的没有转储
        except OSError as e:
            # ⚠️ 权限不足（Minidump 默认要管理员）≠ 没有转储：读不到只能算探测失败，
            # 否则非管理员用户会被告知「本机没有蓝屏转储文件」而看不到已存在的转储。
            return ("unknown",
                    "读不到 Minidump 目录：%s" % (str(e).strip()[:90] or "权限受限"),
                    "以管理员身份运行后再「重新检测」")
        if dumps:
            return ("ok", "有 %d 个蓝屏转储文件可分析" % len(dumps), "")
        return ("no_target", "本机没有蓝屏转储文件",
                "发生一次蓝屏后系统才会生成 .dmp")

    def _smart_probe():
        """本机能直读几块盘的 SMART 磨损/温度（NVMe 规范日志页 / ATA 属性表）。
        """
        try:
            rows = disk_smart(force=True) or []
        except Exception as e:          # 探测本身不许把自检页带崩
            return ("unknown", "SMART 直读失败：%s" % (str(e).strip()[:90] or "未知错误"),
                    "点「重新检测」重试；仍失败可看「磁盘工具」里的 WMI 读数")
        total = len(rows)
        if not total:
            # ⚠️ 这里用 "unknown" 而不是 "fail"：`FEATURE_STATES` 里**没有** "fail"
            # 这个状态，`_add` 遇到不在表里的值会**静默降级**成 "unknown"
            # 写 "fail" 等于写了一句永远走不到的死代码，看着像另有分支，其实没有。
            # 语义上也确实是 unknown：探测本身没拿到数据，不代表这个能力不存在。
            return ("unknown", "读不到物理磁盘列表",
                    "多为存储控制器驱动异常或被安全软件限制；"
                    "可用「磁盘工具」里的磁盘占用扫描代替")
        # 直读成功的盘：`nvme` / `ata` 两个键只在真读到规范数据时才被置 True
        hit = sum(1 for r in rows if r.get("nvme") or r.get("ata"))
        if hit:
            return ("ok", "%d/%d 块盘可直读 SMART" % (hit, total),
                    "健康度、温度、通电时间都会显示")
        return ("no_target", "本机 %d 块盘都读不到 SMART" % total,
                "多为 NVMe 驱动不填 Wear / USB 桥不透传；"
                "健康度会显示为空，这是正常的")

    _add("其它", "蓝屏分析", _bsod_analyze)
    _add("其它", "磁盘 SMART 直读", _smart_probe)

    # ============ 以下为 2026-11-27 补齐的探测（此前只覆盖 34 项，漏了性能调优一大片）============

    # ---------------- 显卡（GPU）性能 ----------------
    def _gpu_switch():
        # HAGS/全屏优化写 HKLM 类键；低延迟/最大性能写 nvlddmkm 键，要 NVIDIA。
        if winreg is None:
            return ("unknown", "当前环境无法读取注册表", "点「重新检测」重试")
        try:
            adapters = gpu_adapters() or []
        except Exception:
            return ("unknown", "枚举显示适配器失败", "点「重新检测」重试")
        nvidia = any((a.get("vendor") or "").lower() == "nvidia" for a in adapters)
        if not admin:
            return ("need_admin", "切换 GPU 性能开关要写 HKLM", _ADMIN_FIX)
        if nvidia:
            return ("ok", "含 NVIDIA 显卡：HAGS / 全屏优化 / 低延迟 / 最大性能 4 个开关都可用", "")
        return ("degraded", "无 NVIDIA 显卡：HAGS / 全屏优化可用；低延迟 / 最大性能需 NVIDIA", "")

    def _gpu_clk_lock():
        if not _nvidia_smi_bin():
            return ("no_cmd", "找不到 nvidia-smi（非 NVIDIA 显卡或无驱动）",
                    "低延迟 / 最大性能开关同样需要 NVIDIA")
        if not admin:
            return ("need_admin", "nvidia-smi 锁频需要管理员权限", _ADMIN_FIX)
        return ("ok", "nvidia-smi 可用，可锁定核心频率（临时生效）", "")

    def _gpu_power_limit():
        if not _nvidia_smi_bin():
            return ("no_cmd", "找不到 nvidia-smi（非 NVIDIA 显卡或无驱动）",
                    "低延迟 / 最大性能开关同样需要 NVIDIA")
        if not admin:
            return ("need_admin", "nvidia-smi 功耗墙需要管理员权限", _ADMIN_FIX)
        return ("ok", "nvidia-smi 可用，可设置功耗上限（临时生效）", "")

    def _gpu_present_detect():
        # ReBAR 要 nvidia-smi；VRR 要 dxdiag；BypassIO 要 fsutil；MPO 是注册表只读。
        have = []
        if _nvidia_smi_bin():
            have.append("ReBAR")
        if shutil.which("dxdiag"):
            have.append("VRR")
        if shutil.which("fsutil"):
            have.append("BypassIO")
        have.append("MPO")
        return ("ok", "可检测：%s" % "、".join(have), "")

    _add("显卡性能", "GPU 性能开关组", _gpu_switch)
    _add("显卡性能", "GPU 锁频", _gpu_clk_lock)
    _add("显卡性能", "GPU 功耗墙", _gpu_power_limit)
    _add("显卡性能", "GPU 呈现检测", _gpu_present_detect)

    # ---------------- CPU 调试 ----------------
    def _cpu_affinity():
        try:
            topo = cpu_topology()
        except Exception:
            topo = None
        if not topo:
            return ("unknown", "读不到 CPU 拓扑", "点「重新检测」重试")
        if not admin:
            return ("need_admin", "绑核要写进程亲和，需要管理员", _ADMIN_FIX)
        mixed = bool(topo.get("p_logicals")) and bool(topo.get("e_logicals"))
        if mixed:
            return ("ok", "大小核混合架构（P %d / E %d），可绑 P/E 核"
                    % (topo.get("p_cores"), topo.get("e_cores")), "")
        return ("degraded", "非大小核架构，只能用「全核 / 仅物理核」绑核", "")

    def _timeslice():
        return _admin_ok("可写 Win32PrioritySeparation 前台/后台时间片策略",
                         "写时间片要改 HKLM，需要管理员")

    _add("CPU 调试", "大小核调度（绑核）", _cpu_affinity)
    _add("CPU 调试", "前台时间片", _timeslice)

    # ---------------- 内存与缓存 ----------------
    def _memory_clear():
        return _admin_ok("可调 NtSetSystemInformation 清理待机内存列表",
                         "需要管理员 + SeProfileSingleProcessPrivilege 特权")

    def _file_cache():
        return _admin_ok("可调系统文件缓存工作集（CacheSet 同机制）",
                         "需要管理员权限")

    def _timer_resolution():
        # ⚠️ 别就地 `ctypes.WinDLL("winmm")` 裸调：feature_probe 整个跑在后台线程里，
        # 裸调没有 argtypes/restype、也不复用 services._win 里已签名的 winmm 句柄。
        # 改用现成的 query_timer_resolution()（NtQueryTimerResolution 只读、签名齐全）。
        try:
            q = query_timer_resolution()
        except Exception as e:
            return ("unknown", "计时器分辨率探测失败：%s" % (str(e).strip()[:60] or "未知"),
                    "点「重新检测」重试")
        if q.get("ok"):
            return ("ok", "可查询计时器分辨率，支持提升精度到 1ms", "")
        return ("unknown", "计时器分辨率查询失败：%s" % (q.get("msg") or "未知"),
                "点「重新检测」重试")

    _add("内存与缓存", "待机内存清理", _memory_clear)
    _add("内存与缓存", "文件缓存调整", _file_cache)
    _add("内存与缓存", "计时器精度", _timer_resolution)

    # ---------------- 存储与音频 ----------------
    def _ntfs_switch():
        return _admin_ok("可写 NtfsDisableLastAccessUpdate / 8dot3 开关",
                         "需要管理员权限")

    def _audio_wake():
        return _admin_ok("可写音频类 PowerSettings 键（保持唤醒）",
                         "需要管理员权限")

    def _mmcss():
        return _admin_ok("可写 MMCSS 音频优先级键",
                         "需要管理员权限")

    def _disk_sleep():
        if not has_powercfg:
            return ("no_cmd", "找不到 powercfg.exe", "检查系统目录是否完整")
        return _admin_ok("powercfg 可写硬盘电源 / 防睡眠超时",
                         "需要管理员权限")

    _add("存储与音频", "NTFS 开关（最后访问 / 8.3）", _ntfs_switch)
    _add("存储与音频", "音频设备保持唤醒", _audio_wake)
    _add("存储与音频", "MMCSS 低延迟音频", _mmcss)
    _add("存储与音频", "硬盘电源 / 防睡眠", _disk_sleep)

    # ---------------- 网络增强 ----------------
    def _net_tuning():
        if shutil.which("netsh") is None:
            return ("no_cmd", "找不到 netsh.exe", "检查系统目录是否完整")
        return _admin_ok("netsh 可用，可设 TCP 自动调优 / QoS / DNS",
                         "需要管理员权限")

    _add("网络增强", "TCP 调优 / QoS / DNS", _net_tuning)

    # ---------------- 其它（补） ----------------
    def _clipboard():
        try:
            ctypes.windll.user32.AddClipboardFormatListener
            return ("ok", "可监听剪贴板变化（AddClipboardFormatListener）", "")
        except Exception:
            return ("no_cmd", "user32.AddClipboardFormatListener 不可用",
                    "检查系统完整性")

    def _undo_center():
        try:
            n = len(history_list(limit=200) or [])
        except Exception:
            return ("unknown", "读取撤销记录失败", "点「重新检测」重试")
        if n:
            return ("ok", "有 %d 个可撤销批次" % n, "")
        return ("no_target", "还没有撤销记录", "先执行一次写操作（优化 / 改名等）")

    def _file_unlock():
        return _admin_ok("可枚举占用文件的进程并结束",
                         "需要管理员权限")

    def _game_mode():
        return _admin_ok("可写游戏模式 / 全屏优化注册表",
                         "需要管理员权限")

    _add("其它", "剪贴板历史", _clipboard)
    _add("其它", "撤销中心", _undo_center)
    _add("其它", "文件解锁", _file_unlock)
    _add("其它", "游戏模式自定义", _game_mode)

    try:
        os.makedirs(os.path.dirname(_FEATURE_PROBE_CACHE), exist_ok=True)
        with open(_FEATURE_PROBE_CACHE, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "rows": out}, f, ensure_ascii=False)
    except Exception:
        pass
    return out


def junk_age_scale(mode=None):
    """档位名 → 缩放系数（未知值按推荐档，绝不返回 None）。"""
    return JUNK_AGE_MODES.get(str(mode or JUNK_AGE_DEFAULT).strip().lower(), 1.0)




def _file_old_enough(path, cutoff):
    """文件是否「够旧」。cutoff=None 表示不限制。
    """
    if cutoff is None:
        return True
    try:
        return os.path.getmtime(path) <= cutoff
    except OSError:
        return False


_TRASH_PREFIX = ".wtb-trash-"
_TRASH_Q = []
_TRASH_ACTIVE = set()
_TRASH_LOCK = threading.Lock()
_TRASH_THREAD = None


def _trash_worker():
    """后台删 staging 目录：清理只需 rename 到 staging，真正 unlink 在这里慢慢做。"""
    global _TRASH_THREAD
    while True:
        with _TRASH_LOCK:
            if not _TRASH_Q:
                _TRASH_THREAD = None
                return
            p = _TRASH_Q.pop(0)
            _TRASH_ACTIVE.add(p)
        try:
            shutil.rmtree(p, ignore_errors=True)
        except Exception:
            pass
        finally:
            with _TRASH_LOCK:
                _TRASH_ACTIVE.discard(p)


def _schedule_trash_delete(path):
    """把 staging 目录交给后台删除线程（不阻塞界面）。"""
    global _TRASH_THREAD
    if not path:
        return
    with _TRASH_LOCK:
        if path in _TRASH_ACTIVE or path in _TRASH_Q:
            return
        _TRASH_Q.append(path)
        if _TRASH_THREAD is None or not _TRASH_THREAD.is_alive():
            _TRASH_THREAD = threading.Thread(target=_trash_worker,
                                             name="wtb-trash-del", daemon=True)
            _TRASH_THREAD.start()


def _make_staging(base):
    """在 target 根下创建同卷 staging 目录（rename 不跨卷）。"""
    p = os.path.join(base, "%s%d-%s" % (_TRASH_PREFIX, os.getpid(), uuid.uuid4().hex[:8]))
    try:
        os.makedirs(p, exist_ok=False)
        return p
    except OSError:
        return None


def _staging_path(staging):
    return os.path.join(staging, "x" + uuid.uuid4().hex[:12])


def _move_to_staging(src, staging):
    if not staging:
        return False
    try:
        os.rename(src, _staging_path(staging))
        return True
    except OSError:
        return False


def _fast_remove_file(fp, staging=None):
    """旧文件优先 rename 进 staging（后台删），失败再直接 unlink。返回是否成功。"""
    if staging and _move_to_staging(fp, staging):
        return True
    try:
        os.remove(fp)
        return True
    except OSError:
        return False


def _rmtree_count(path):
    """兜底递归删（rename 失败时）；返回 (释放字节, 错误数)。"""
    freed = errors = 0
    try:
        for dp, _dn, fn in os.walk(path, topdown=False):
            for f in fn:
                fp = os.path.join(dp, f)
                try:
                    freed += os.path.getsize(fp)
                except OSError:
                    pass
                if not _fast_remove_file(fp):
                    errors += 1
            try:
                os.rmdir(dp)
            except OSError:
                pass
    except OSError:
        errors += 1
    return freed, errors


def _prune_tree(path, cutoff, staging):
    """扫描并清理一个目录树；**全是旧文件/空目录时只返回 all_old，不删** 交给上层整目录 rename。
    返回 (all_old, total_size, freed_if_mixed, errors)。"""
    try:
        with os.scandir(path) as it:
            ents = list(it)
    except OSError:
        return False, 0, 0, 1
    if not ents:
        return True, 0, 0, 0
    all_old = True
    total = freed = errors = 0
    old_dirs, old_files = [], []
    for e in ents:
        try:
            st = e.stat(follow_symlinks=False)
        except OSError:
            all_old = False
            errors += 1
            continue
        # 重解析点（junction / symlink）保守跳过，绝不跨出去删
        if (getattr(st, "st_file_attributes", 0) or 0) & 0x400:
            all_old = False
            continue
        if e.is_dir(follow_symlinks=False):
            sub_all, sub_sz, sub_fr, sub_err = _prune_tree(e.path, cutoff, staging)
            if sub_all:
                total += sub_sz
                old_dirs.append((e.path, sub_sz))
            else:
                all_old = False
                freed += sub_fr
                errors += sub_err
            continue
        if cutoff is not None and st.st_mtime > cutoff:
            all_old = False
            continue
        total += st.st_size
        old_files.append((e.path, st.st_size))
    if all_old:
        return True, total, 0, 0
    for p, sz in old_dirs:
        if _move_to_staging(p, staging):
            freed += sz
        else:
            f2, e2 = _rmtree_count(p)
            freed += f2
            errors += e2
    for p, sz in old_files:
        if _fast_remove_file(p, staging):
            freed += sz
        else:
            errors += 1
    return False, total, freed, errors


def _prune_dir(path, cutoff, collect=None, staging=None):
    """递归删掉目录里「够旧」的文件，空目录一并删掉。返回 (释放字节, 错误数)。

    collect 非空：只收集待删文件（回收站模式，文件还没真删）。
    staging 非空（清理页 fast 路径）：整棵目录都是旧文件时直接 rename 到同卷 staging，
    单文件/子目录同理；真正 unlink 交给后台线程，避免成千上万次同步删除卡住界面。
    """
    if collect is not None:
        freed = errors = 0
        for dp, _dn, fn in os.walk(path, topdown=False):
            for f in fn:
                fp = os.path.join(dp, f)
                if not _file_old_enough(fp, cutoff):
                    continue
                try:
                    freed += os.path.getsize(fp)
                except OSError:
                    pass
                collect.append(fp)
        return freed, errors

    if staging is not None and os.path.isdir(path):
        all_old, size, freed, errors = _prune_tree(path, cutoff, staging)
        if all_old:
            if _move_to_staging(path, staging):
                return size, 0
            return _rmtree_count(path)
        return freed, errors

    # 老路径（无 staging：直接同步删；兜底保持行为/测试兼容）
    freed = 0
    errors = 0
    for dp, _dn, fn in os.walk(path, topdown=False):
        for f in fn:
            fp = os.path.join(dp, f)
            if not _file_old_enough(fp, cutoff):
                continue
            try:
                freed += os.path.getsize(fp)
            except OSError:
                pass
            try:
                os.remove(fp)
            except OSError:
                errors += 1
        try:
            if not os.listdir(dp):
                os.rmdir(dp)
        except OSError:
            pass
    return freed, errors






def _glob_dirs(pattern):
    """kind=glob 的路径展开（如 %LOCALAPPDATA%\\Packages\\*\\LocalCache）。"""
    try:
        import glob as _glob
        return sorted(p for p in _glob.glob(pattern) if os.path.isdir(p))
    except Exception:
        return []


# ---- 垃圾目录体积缓存（启动后台扫描 / 体检 / 清理页会重复扫同一批目录）----
# wu_cache 这类大目录单次遍历要 20 秒（12.5 万文件 / 14.7 万目录），启动后台扫描
# 和概览页自动体检各扫一遍就是 40 秒。只缓存 **无年龄过滤（age<=0）** 的目录项：
# 结果只取决于目录内容，用「TTL 30 分钟 + 顶层目录 mtime 未变」判定有效。
_JUNK_SIZE_CACHE = {}
_JUNK_SIZE_LOCK = threading.Lock()
_JUNK_INFLIGHT = {}                 # key → Event：同一目录并发请求只扫一遍
_JUNK_SIZE_TTL = 1800.0
_JUNK_CACHE_FILE = os.path.join(DATA, "junk_size_cache.json")


def _junk_cache_load_locked():
    if _JUNK_SIZE_CACHE:
        return
    try:
        with open(_JUNK_CACHE_FILE, "r", encoding="utf-8") as f:
            d = json.load(f) or {}
        for k, v in d.items():
            if isinstance(v, (list, tuple)) and len(v) == 4:
                _JUNK_SIZE_CACHE[k] = [v[0], float(v[1]), int(v[2]), int(v[3])]
    except Exception:
        pass


def _junk_cache_save_locked():
    try:
        os.makedirs(os.path.dirname(_JUNK_CACHE_FILE), exist_ok=True)
        with open(_JUNK_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(_JUNK_SIZE_CACHE, f, ensure_ascii=False)
    except Exception:
        pass


def junk_size_cache_clear():
    """清理垃圾后调用：目录内容变了，体积缓存作废。"""
    with _JUNK_SIZE_LOCK:
        _JUNK_SIZE_CACHE.clear()
        try:
            os.remove(_JUNK_CACHE_FILE)
        except OSError:
            pass


def _junk_dir_size_cached(tid, path, age):
    try:
        top_m = os.stat(path).st_mtime_ns
    except OSError:
        return dir_size(path, min_age_hours=age)
    # 年龄过滤也要缓存：24h 档的热门目录（%TEMP% 上万文件）每次扫描都重走一遍太慢；
    # 时间阈值 3 分钟内几乎不变，TTL 缩短到 180s，顶层 mtime 变了仍立即失效。
    key = "%s|%s|%s" % (tid, int(age or 0), path)
    ttl = _JUNK_SIZE_TTL if not age else min(_JUNK_SIZE_TTL, 180.0)
    now = time.time()
    with _JUNK_SIZE_LOCK:
        _junk_cache_load_locked()
        e = _JUNK_SIZE_CACHE.get(key)
        if e and e[0] == top_m and now - e[1] < ttl:
            return int(e[2]), int(e[3])
        ev = _JUNK_INFLIGHT.get(key)
        if ev is None:
            ev = threading.Event()
            _JUNK_INFLIGHT[key] = ev
            owner = True
        else:
            owner = False
    if not owner:
        # 启动后台扫描 / 概览页自动体检会同时要 wu_cache：只让一个线程扫，
        # 其它等它（否则两个 20 秒的目录遍历并发跑两遍）。
        ev.wait(timeout=180)
        with _JUNK_SIZE_LOCK:
            e = _JUNK_SIZE_CACHE.get(key)
            if e:
                return int(e[2]), int(e[3])
        return dir_size(path, min_age_hours=age)
    try:
        size, n = dir_size(path, min_age_hours=age)
        with _JUNK_SIZE_LOCK:
            _JUNK_SIZE_CACHE[key] = [top_m, now, int(size), int(n)]
            _junk_cache_save_locked()
        return size, n
    finally:
        with _JUNK_SIZE_LOCK:
            _JUNK_INFLIGHT.pop(key, None)
        ev.set()


def junk_item_size(tid, age_scale=1.0):
    """只扫描一个垃圾项（供 UI 逐项并行统计）。按档位过滤文件年龄。"""
    if tid == "recyclebin":
        return dict(JUNK_RECYCLE, size=recycle_bin_size(), files=0)
    for t in junk_targets(age_scale):
        if t["id"] != tid:
            continue
        age = t.get("min_age_hours") or 0
        if t["kind"] == "file":
            _p = t["path"]
            if not os.path.isfile(_p):
                return dict(t, size=0, files=0)
            if not _file_old_enough(_p, _age_cutoff(age)):
                return dict(t, size=0, files=0)
            try:
                return dict(t, size=os.path.getsize(_p), files=1)
            except OSError:
                return dict(t, size=0, files=0)
        if t["kind"] == "hiber":
            # 休眠文件：报 hiberfil.sys 实际体积 + 休眠开关（UI 据此显示「恢复休眠」）
            _st = hiber_state()
            _sz = int(_st.get("size") or 0)
            return dict(t, size=_sz, files=1 if _sz else 0,
                        enabled=bool(_st.get("enabled")))
        if t["kind"] == "info":
            # 仅报告项：只统计体积（不进可清理合计、不可勾选）
            _p = t["path"]
            if os.path.isfile(_p):
                try:
                    return dict(t, size=os.path.getsize(_p), files=1)
                except OSError:
                    return dict(t, size=0, files=0)
            _s, _n = _junk_dir_size_cached(tid, _p, 0)
            return dict(t, size=_s, files=_n)
        if t["kind"] == "evtlog":
            # 事件日志：只算「>256 KB、能清空」的 .evtx（与 clean_junk 同一口径）
            _s, _n = evtlog_size()
            return dict(t, size=_s, files=_n)
        if t["kind"] == "glob":
            size, n = 0, 0
            for d in _glob_dirs(t["path"]):
                s, m = _junk_dir_size_cached(tid, d, age)
                size += s
                n += m
            return dict(t, size=size, files=n)
        if t["kind"] == "files":
            # 只统计 thumbcache_*.db / iconcache_*.db（与清理白名单一致，
            # 否则预览是整个 Explorer 目录、实际只删其中几项 → 用户觉得「扫不干净」）
            _size, _n = 0, 0
            _p = t["path"]
            if os.path.isdir(_p):
                _cut = _age_cutoff(age)
                try:
                    for _e in os.listdir(_p):
                        if not _e.lower().startswith(("thumbcache_", "iconcache_")):
                            continue
                        _fp = os.path.join(_p, _e)
                        try:
                            if not os.path.isfile(_fp):
                                continue
                            if _cut is not None and os.path.getmtime(_fp) > _cut:
                                continue
                            _size += os.path.getsize(_fp)
                            _n += 1
                        except OSError:
                            pass
                except OSError:
                    pass
            return dict(t, size=_size, files=_n)
        size, n = _junk_dir_size_cached(tid, t["path"], age)
        return dict(t, size=size, files=n)
    return None


def scan_junk(age_scale=1.0):
    """全量扫描（并行）。UI 目前用 junk_item_size 逐项显示，此函数保留作兜底。"""
    tids = [t["id"] for t in junk_targets(age_scale)] + ["recyclebin"]
    out = {}
    try:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=6) as ex:
            for r in ex.map(lambda i: junk_item_size(i, age_scale), tids):
                if r:
                    out[r["id"]] = r
    except Exception:
        for t in tids:
            r = junk_item_size(t)
            if r:
                out[r["id"]] = r
    order = [t["id"] for t in junk_targets()] + ["recyclebin"]
    return [out[i] for i in order if i in out]




















# 整盘占用扫描的「会话状态」：暂停之后能**接着扫**，而不是从头再来。
# 同时只可能有一个整盘扫描在跑，所以只保留一份。
_DISK_SESSION = {}

# 扫描时顺手记下来的「大文件」阈值与条数上限。
# 为什么要顺手记：目录表只回答「哪个文件夹大」，但用户真正想清理的常常是
# 「哪个**文件**大」。每个文件都存下来会撑爆内存（整盘几十万个），所以只留
# ≥ 这个阈值的；16 MB 在家用机上通常几千条，占几 MB。
_BIG_FILE_MIN = 16 * 1024 * 1024
_BIG_FILE_CAP = 20000

# 扫描期间「实时大小」的每目录批量：每凑够这么多**文件**就把这一层新增的字节
# 沿祖先链累加一次。太小则每层都往根走一遍（整盘几百万文件会明显拖慢），
# 太大则界面上的数字一跳一跳的。
_LIVE_FLUSH_FILES = 512

# `on_live` / `on_tick` 的节流间隔（秒）。界面每 400ms 取一批，比这更勤也没人看，
# 白费 CPU。设成模块级是为了测试能调小它（不然秒级小目录扫完也等不到一次回报）。
_LIVE_TICK_SECS = 0.4


def disk_scan_reset():
    """丢掉暂停中的扫描状态（换盘 / 重新开始扫描时调）。"""
    _DISK_SESSION.clear()


def disk_usage_scan(drive, top=None, min_size=0, on_dir=None, on_tick=None,
                    should_stop=None, resume=False, max_dirs=None, on_live=None):
    """整盘占用扫描：**每算完一个目录就回报一个**（流式）。只读，不依赖索引。
    的事（塞进列表），绝对不要碰控件。

    """
    root = drive.rstrip("\\/") + "\\"
    # ⚠️ st 必须**就是** _DISK_SESSION 本身：早先写成「本地 dict + update 一份」，
    # 结果标量（total / n_files）只落在本地那份上，暂停后会话里是 0，续扫时数字全错。
    st = _DISK_SESSION
    if not (resume and st.get("drive") == drive):
        st.clear()
        st.update({"drive": drive, "stack": [(root, False)], "own": {}, "cnt": {},
                   "parent": {}, "sizes": {}, "nf": {}, "total": 0, "n_files": 0,
                   "n_dirs": 0, "t0": time.time(), "root": root,
                   "root_n": _norm_path(root),
                   # 实时大小（扫描中给界面看）：live[norm] = 该子树**已发现**的字节
                   "live": {}, "liven": {}, "cur": "", "big": []})
    stack = st["stack"]
    own, cnt, parent = st["own"], st["cnt"], st["parent"]
    sizes, nf = st["sizes"], st["nf"]
    live, liven, big = st["live"], st["liven"], st["big"]
    last_tick = 0.0
    stopped = False
    truncated = False

    def _flush(ck, delta, dfile):
        """把「刚发现的直接文件」沿祖先链累加进 live/liven。

        ⚠️ 从 `ck` **自己**开始，不是从它的父目录 —— `live[X]` 的语义是
        「X 的子树里目前已发现的字节」，既含 X 自己的直接文件，也含各级子孙
        累加上来的部分。这样某目录扫完时 `live[X]` 恰好等于它的最终大小，
        界面上的数字不会在「完成」那一刻突然一跳。
        """
        node = ck
        while node:
            live[node] = live.get(node, 0) + delta
            liven[node] = liven.get(node, 0) + dfile
            node = parent.get(node)

    def _tick(force=False):
        """节流回报：总进度 + **当前目录链的实时大小**。"""
        nonlocal last_tick
        now = time.time()
        if not force and now - last_tick <= _LIVE_TICK_SECS:
            return
        last_tick = now
        if on_tick is not None:
            try:
                on_tick(st["n_files"], st["n_dirs"], st["total"])
            except Exception:
                pass
        if on_live is None:
            return
        node, guard = st.get("cur") or "", 0
        while node and guard < 64:
            guard += 1
            k = _norm_path(node)
            rel = ""
            if node.startswith(st["root"]):
                rel = node[len(st["root"]):].strip("\\")
            try:
                on_live(node, live.get(k, 0), liven.get(k, 0),
                        rel.count("\\") + 1 if rel else 0)
            except Exception:
                pass
            up = os.path.dirname(node.rstrip("\\/"))
            if not up or up == node:
                break
            node = up

    while stack:
        cur, done = stack.pop()
        ck = _norm_path(cur)
        if not done:
            own[ck] = 0
            cnt[ck] = 0
            st["cur"] = cur            # 实时回报「现在扫到哪个目录了」
            flushed, flushed_n = 0, 0
            stack.append((cur, True))
            try:
                with os.scandir(cur) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                parent[_norm_path(e.path)] = ck
                                stack.append((e.path, False))
                                st["n_dirs"] += 1
                            elif e.is_file(follow_symlinks=False):
                                sz = e.stat(follow_symlinks=False).st_size
                                own[ck] += sz
                                cnt[ck] += 1
                                st["total"] += sz      # 整盘合计按**文件**累加
                                st["n_files"] += 1     # 否则会把每层目录重算一遍
                                if sz >= _BIG_FILE_MIN and len(big) < _BIG_FILE_CAP:
                                    big.append((e.path, sz))
                                # 攒够一批就把这一层新增的字节推给祖先，
                                # 否则一个几十万文件的目录要等整层扫完界面才动
                                if cnt[ck] - flushed_n >= _LIVE_FLUSH_FILES:
                                    _flush(ck, own[ck] - flushed,
                                           cnt[ck] - flushed_n)
                                    flushed, flushed_n = own[ck], cnt[ck]
                                    _tick()
                        except OSError:
                            continue
            except OSError:
                pass
            if cnt[ck] > flushed_n:        # 这一层最后不足一批的余量
                _flush(ck, own[ck] - flushed, cnt[ck] - flushed_n)
        else:
            sz, fc = own.get(ck, 0), cnt.get(ck, 0)
            sizes[ck], nf[ck] = sz, fc
            if ck != st["root_n"]:
                p = parent.get(ck)
                if p:
                    own[p] = own.get(p, 0) + sz
                    cnt[p] = cnt.get(p, 0) + fc
                if on_dir is not None:
                    try:
                        rel = cur[len(st["root"]):].strip("\\")
                        on_dir(cur, sz, fc, rel.count("\\") + 1 if rel else 0)
                    except Exception:
                        pass
            if max_dirs is not None and len(sizes) >= max_dirs:
                truncated = True
                break
        if should_stop is not None and should_stop():
            stopped = True
            break
        _tick()

    # 先把要用的都取出来：st 就是会话本身，下面要清它，先读后清
    total = st["total"]
    n_files = st["n_files"]
    n_dirs = st["n_dirs"]
    secs = round(time.time() - st["t0"], 1)
    root_s, root_n_s = st["root"], st["root_n"]
    keep = stopped or truncated          # 没跑完 → 留着会话给「继续扫描」
    rows = []
    for k, v in sizes.items():
        if v < min_size or k == root_n_s:
            continue
        p = k.replace("/", "\\")
        rel = p[len(os.path.normpath(root_s)):].strip("\\")
        rows.append({"path": p, "bytes": v, "files": nf.get(k, 0),
                     "pct": round(v * 100.0 / total, 1) if total else 0.0,
                     "depth": rel.count("\\") + 1 if rel else 0,
                     "system": _is_protected_dir(p)})
    rows.sort(key=lambda x: -x["bytes"])
    if not keep:
        st.clear()
    return {"rows": rows[:top] if top else rows, "total": total, "files": n_files,
            "dirs": n_dirs, "secs": secs, "stopped": stopped,
            "truncated": truncated, "done": not keep, "big": big}




# 批次B：注册表清理 / 备份还原中心
#
# 铁律（与残留清理一致）：
#   ① 扫描只读；② 任何删除都先导出 .reg 备份，**备份失败直接拒绝**；
#   ③ 删除后回读复核；④ 判定宁漏勿错 —— 把活的注册表项当"无效"删掉会毁掉软件。
def _key_exists(hive, sub):
    root = _HIVE_KEYS.get(hive) if winreg else None
    if root is None or not sub:
        return False
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_READ):
            return True
    except OSError:
        return False












_NOT_A_PROGID = {"video", "audio", "image", "text", "document", "system",
                 "application", "folder", "directory",
                 # PerceivedType 的其它取值（Windows 文档里的一整组）：
                 # 把 `compressed` 当 ProgID 去查，`.cab` / `.gz` 必然被误报成
                 # 「默认打开程序 compressed 未注册」（实测踩过）。
                 "compressed", "developers", "game", "contact", "unknown",
                 "shortcut", "certificate", "driver", "font", "link"}


def _looks_like_progid(s):
    """`HKCR\\.ext` 的默认值有两种含义：**ProgID**（WPS.Docx.6）或
    **MIME 类型 / PerceivedType**（application/x-compressed、video）。
    把后者当 ProgID 去查注册表，必然报一堆「未注册」的假无效项。"""
    s = str(s or "").strip()
    if not s or "/" in s or " " in s or "," in s:
        return False
    return s.lower() not in _NOT_A_PROGID


# 注册表无效项扫描：按「小类」分扫 + 分类清理
#
# 旧版是一把梭全扫、全局上限 300 —— CLSID 一类就能把名额吃满，用户看到的
# 常常只有两三类，观感就是「读不全」。现在：
#   · 每个小类**单独限量**，谁也挤不掉谁；
#   · UI 先让用户勾选要扫哪几类，扫完按类分组，也能按类清理。
# 删除依旧走 registry_issue_clean（先备份 .reg → 删 → 回读复核）。
REG_CATEGORIES = (
    # (id, 名称, 一句话说明, 是否默认勾选, 风险档 recommend/ok/weak)
    ("com_server", "无效的 ActiveX / COM 组件",
     "COM 类登记的 DLL / EXE 已经不存在", True, "recommend"),
    ("com_ref", "无效的 COM 引用",
     "AppID / 类型库 / 代理存根指向的登记缺失", True, "ok"),
    ("filetype", "无效的文件类型关联",
     ".xxx 的默认打开程序或选定的打开方式已被卸载", True, "recommend"),
    ("shellex", "无效的右键菜单扩展",
     "右键菜单处理程序指向的 COM 类不存在", True, "ok"),
    ("apppath", "无效的应用程序路径",
     "App Paths 里登记的程序不存在", True, "ok"),
    ("sound", "无效的声音事件",
     "声音事件指定的音频文件不存在", True, "ok"),
    ("font", "无效的字体登记",
     "字体表里登记的字体文件不存在", True, "ok"),
    ("shareddll", "无效的共享 DLL 计数",
     "共享 DLL 计数指向的文件不存在", True, "ok"),
    ("startup", "无效的启动项",
     "开机启动项指向的程序不存在", True, "ok"),
    ("autostart", "无效的其他自启动位置",
     "Winlogon / AppInit_DLLs / BootExecute 等位置指向的文件不存在", True, "ok"),
    ("com_cat", "无效的组件类别",
     "组件类别（Component Categories）登记的接口不存在", True, "ok"),
    ("protocol", "无效的协议处理器",
     "自定义协议（http、steam:// 这类）指向的程序不存在", True, "ok"),
    ("installer", "无效的安装信息",
     "「已安装程序」的安装目录或卸载程序不存在", False, "weak"),
    ("service", "无效的服务 / 系统驱动",
     "服务或驱动登记的镜像文件不存在", False, "weak"),
    ("firewall", "无效的防火墙规则",
     "防火墙规则引用的程序不存在（数量多）", False, "weak"),
    ("muicache", "无效的 MUI 缓存记录",
     "程序显示名缓存指向的 exe 已不存在（数量多）", False, "weak"),
    ("history", "无效的历史记录",
     "「运行」「地址栏」「最近打开」里指向的文件已不存在", False, "weak"),
    ("com_interface", "无效的 COM 接口",
     "接口登记的代理存根类不存在（枚举近 3 万项，较慢）", False, "weak"),
)
REG_CAT_NAMES = {c[0]: c[1] for c in REG_CATEGORIES}
REG_CAT_DESC = {c[0]: c[2] for c in REG_CATEGORIES}
REG_CAT_WEAK = {c[0] for c in REG_CATEGORIES if c[4] == "weak"}
REG_CAT_DEFAULT = tuple(c[0] for c in REG_CATEGORIES if c[3])


def _reg_missing(p):
    """路径是否**确定不存在**。只要拿不准就返回 False —— 宁可漏报不误报
    （把活的注册表项当无效删掉，会毁掉别人的软件）。"""
    s = str(p or "").strip().strip('"')
    if not s or "%" in s or "*" in s or "?" in s:
        return False
    s = os.path.expandvars(s)
    if "%" in s or not (len(s) > 3 and s[1:3] == ":\\") and not s.startswith("\\\\"):
        return False
    try:
        return not os.path.exists(s)
    except (OSError, ValueError):
        return False


def _reg_exe_only(p):
    """把「可执行文件路径 + 命令行参数」切成纯路径。
    """
    s = str(p or "").strip()
    if not s:
        return ""
    m = re.match(r'^"([^"]+)"', s)
    if m:
        return m.group(1)
    # 参数分隔符不止空格：`Photoshop.exe/Automation`、`x.exe/a` 这种斜杠写法
    # 很常见（实测漏掉 → 装着的 Photoshop 被报「文件不存在」，8 条误报）。
    m = re.search(r"\.(?:exe|dll|ocx|cpl|com|sys)(?=$|[\s,;/])", s, re.I)
    if m:
        return s[:m.end()]
    return s


def _reg_scan_com(clsid_cap, limit):
    """COM 类：一次 CLSID 遍历同时产出「服务器文件不存在」与「引用缺失」两类。
    """
    srv, ref = [], []
    for clsid in _subkeys("HKCR", "CLSID", clsid_cap):
        base = "CLSID\\%s" % clsid
        for sub in ("InprocServer32", "LocalServer32", "InprocHandler32"):
            # 只要默认值 → only_default=True（不再误报截断，且不受值顺序影响）
            for vn, _t, vd in _reg_values("HKCR", "%s\\%s" % (base, sub), 4,
                                          only_default=True):
                if vn != "":
                    continue
                if _reg_missing(_reg_exe_only(vd)):
                    srv.append({"kind": "invalid_com_server", "hive": "HKCR",
                                "path": "\\%s\\%s" % (base, sub), "value": "",
                                "why": "COM 类的 %s 指向的文件不存在：%s"
                                       % (sub, _reg_exe_only(vd)[:60])})
                break
        for vn, _t, vd in _reg_values("HKCR", base, 40):
            if not isinstance(vd, str) or not vd:
                continue
            v = vd.strip()
            if vn == "AppID":
                if not _key_exists("HKCR", "AppID\\%s" % v):
                    ref.append({"kind": "invalid_appid", "hive": "HKCR",
                                "path": "\\" + base, "value": vn,
                                "why": "COM 类引用的 AppID「%s」未登记" % v})
            elif vn == "TypeLib":
                if not _key_exists("HKCR", "TypeLib\\%s" % v):
                    ref.append({"kind": "invalid_typelib", "hive": "HKCR",
                                "path": "\\" + base, "value": vn,
                                "why": "COM 类引用的类型库「%s」不存在" % v})
            elif vn in ("ProxyStubClsid32", "ProxyStubClsid"):
                tgt = v.strip("{}")
                if not _key_exists("HKCR", "CLSID\\{%s}" % tgt):
                    ref.append({"kind": "invalid_proxystub", "hive": "HKCR",
                                "path": "\\" + base, "value": vn,
                                "why": "COM 代理存根指向的类不存在：{%s}" % tgt})
        if len(srv) >= limit and len(ref) >= limit:
            break
    return srv[:limit], ref[:limit]


def _hkcr_root_names(cap=20000):
    """HKCR 根下的子键名（`.ext` 与协议处理器都从这里筛，只枚举一次）。

    ⚠️ 不能用 `_subkeys("HKCR", "")` —— 那个函数对空 sub 直接返回 []（会一条都
    扫不到，实测踩过）。
    """
    out = []
    root = _HIVE_KEYS.get("HKCR") if winreg else None
    if root is None:
        return out
    try:
        with winreg.OpenKey(root, "", 0, winreg.KEY_READ) as k:
            n = winreg.QueryInfoKey(k)[0]
            for i in range(min(n, cap)):
                try:
                    out.append(winreg.EnumKey(k, i))
                except OSError:
                    break
    except OSError:
        pass
    return out


def _reg_scan_filetype(ext_cap, limit):
    """无效文件关联：.ext 的 ProgID 未注册 / 用户选定的打开方式已卸载。
    """
    out = []
    exts = [nm for nm in _hkcr_root_names(ext_cap)
            if nm.startswith(".") and len(nm) > 1]
    for ext in exts:
        # ⚠️ 必须读**默认值**，不能「枚举第一个值」。`EnumValue` 是按索引来的，
        # `.cab` 的第一个值是 `PerceivedType=compressed`，被当成程序名去查 →
        # 报「默认打开程序 compressed 未注册」（实测的假阳性）。
        ex, _t, vd = reg_read("HKCR\\%s" % ext, "")
        if ex:
            pg = str(vd or "").strip()
            if _looks_like_progid(pg) and not _key_exists("HKCR", "\\%s" % pg):
                out.append({"kind": "invalid_filetype", "hive": "HKCR",
                            "path": "\\%s" % ext, "value": "", "weak": False,
                            "why": "文件类型 .%s 的默认打开程序「%s」未注册"
                                   % (ext[1:], pg)})
        uc = "\\FileExts\\%s\\UserChoice" % ext
        ex, _t, ud = reg_read("HKCR" + uc, "ProgId")
        if ex and isinstance(ud, str) and ud and not _key_exists("HKCR", "\\%s" % ud):
            out.append({"kind": "invalid_filetype", "hive": "HKCR",
                        "path": uc, "value": "ProgId", "weak": False,
                        "why": "文件类型 .%s 选定的打开方式「%s」已卸载"
                               % (ext[1:], ud)})
        for pn, _t, pd in _reg_values("HKCR", "\\%s\\OpenWithProgids" % ext, 40):
            if not pd or not pn or _key_exists("HKCR", "\\%s" % pn):
                continue
            out.append({"kind": "invalid_filetype_openwith", "hive": "HKCR",
                        "path": "\\%s\\OpenWithProgids" % ext, "value": pn,
                        "weak": True,
                        "why": "文件类型 .%s 的候选打开方式「%s」未注册"
                               % (ext[1:], pn)})
        if len(out) >= limit:
            break
    return out[:limit]


_SHELLEX_ROOTS = (
    r"*\shellex\ContextMenuHandlers", r"*\shellex\PropertySheetHandlers",
    r"AllFilesystemObjects\shellex\ContextMenuHandlers",
    r"Directory\shellex\ContextMenuHandlers",
    r"Directory\Background\shellex\ContextMenuHandlers",
    r"Directory\shellex\PropertySheetHandlers",
    r"Folder\shellex\ContextMenuHandlers",
    r"Drive\shellex\ContextMenuHandlers",
    r"Drive\shellex\PropertySheetHandlers",
    r"LibraryFolder\shellex\ContextMenuHandlers",
    r"lnkfile\shellex\ContextMenuHandlers",
)


def _reg_scan_shellex(limit):
    """右键菜单扩展：处理程序的 CLSID 整条不存在（不是「服务器文件丢了」，
    那种已被 com_server 覆盖）。"""
    out = []
    for root in _SHELLEX_ROOTS:
        for name in _subkeys("HKCR", root, 400):
            for vn, _t, vd in _reg_values("HKCR", "%s\\%s" % (root, name), 2,
                                          only_default=True):
                if vn != "":
                    continue
                clsid = str(vd or "").strip()
                if clsid.startswith("{") and not _key_exists("HKCR", "CLSID\\%s" % clsid):
                    out.append({"kind": "invalid_shellex", "hive": "HKCR",
                                "path": "\\%s\\%s" % (root, name), "value": "",
                                "why": "右键菜单处理程序指向的 COM 类不存在：%s"
                                       % clsid})
                break
            if len(out) >= limit:
                return out
    return out


_APPPATH_KEYS = (
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths"),
    ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
)


def _reg_scan_apppath(limit):
    out = []
    for hive, base in _APPPATH_KEYS:
        for name in _subkeys(hive, base, 600):
            for vn, _t, vd in _reg_values(hive, "%s\\%s" % (base, name), 4,
                                          only_default=True):
                if vn != "":
                    continue
                if _reg_missing(_reg_exe_only(vd)):
                    out.append({"kind": "invalid_apppath", "hive": hive,
                                "path": "\\%s\\%s" % (base, name), "value": "",
                                "why": "App Paths 登记的「%s」已不存在：%s"
                                       % (name, _reg_exe_only(vd)[:56])})
                break
            if len(out) >= limit:
                return out
    return out


def _reg_scan_sound(limit):
    """声音事件：HKCU\\AppEvents\\Schemes\\Apps\\<程序>\\<事件>\\<方案>\\(默认) = .wav"""
    out = []
    base = r"AppEvents\Schemes\Apps"
    for app in _subkeys("HKCU", base, 200):
        a = "%s\\%s" % (base, app)
        for ev in _subkeys("HKCU", a, 100):
            e = "%s\\%s" % (a, ev)
            for sch in _subkeys("HKCU", e, 20):
                s2 = "%s\\%s" % (e, sch)
                for vn, _t, vd in _reg_values("HKCU", s2, 2, only_default=True):
                    if vn != "":
                        continue
                    if _reg_missing(vd):
                        out.append({"kind": "invalid_sound", "hive": "HKCU",
                                    "path": "\\" + s2, "value": "",
                                    "why": "声音事件指定的音频文件不存在：%s"
                                           % str(vd)[:56]})
                    break
                if len(out) >= limit:
                    return out
    return out


def _reg_scan_font(limit):
    """字体登记：值名是显示名，数据是文件名（可能只有 basename）。"""
    out = []
    key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    fonts = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts")
    for vn, _t, vd in _reg_values("HKLM", key, 2000):
        if not isinstance(vd, str) or not vd.strip():
            continue
        f = vd.strip()
        if len(f) > 3 and f[1:3] == ":\\":
            p = f
        elif "\\" in f:
            p = os.path.join(fonts, os.path.basename(f))
        else:
            p = os.path.join(fonts, f)
        if _reg_missing(p):
            out.append({"kind": "invalid_font", "hive": "HKLM",
                        "path": "\\" + key, "value": vn,
                        "why": "字体表登记的「%s」文件不存在" % f[:52]})
        if len(out) >= limit:
            break
    return out


def _reg_scan_shareddll(limit):
    """共享 DLL 计数：值名就是文件全路径。"""
    out = []
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\SharedDLLs"
    for vn, _t, _vd in _reg_values("HKLM", key, 3000):
        if _reg_missing(vn):
            out.append({"kind": "invalid_shareddll", "hive": "HKLM",
                        "path": "\\" + key, "value": vn,
                        "why": "共享 DLL 计数指向的文件不存在：%s" % str(vn)[:60]})
        if len(out) >= limit:
            break
    return out


def _reg_scan_startup(limit):
    """无效启动项（复用残留扫描那套：只认绝对路径且确实不存在的）。"""
    out = []
    for it in _orphan_startup(limit):
        out.append({"kind": "invalid_startup", "hive": it["hive"],
                    "path": it["path"], "value": it["value"], "weak": False,
                    "why": "启动项「%s」指向的程序已不存在" % it["value"]})
    return out


def _reg_scan_installer(limit):
    """「已安装程序」记录指向的安装目录 / 卸载程序不存在。

    ⚠️ weak：删掉这条记录，程序会从「已安装」列表里消失。对已被用户手工
    删掉目录的程序这是"清理"，对装在别处（U 盘、绿色路径）的程序就是误伤，
    所以默认不勾，由用户自己确认。
    """
    out = []
    for hive in ("HKLM", "HKCU"):
        for sub in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
            for name in _subkeys(hive, sub, 900):
                vals = {}
                # cap 200：ARP 键里的 `DisplayName` / `UninstallString` 通常排在
                # 前面，但第三方安装器往里塞几十上百个值很常见（本机 VLC 那条
                # 有 147 个值）。原来写 40 会漏读后面的值 → 明明目录没了却判不出来。
                for n, _t, d in _reg_values(hive, "%s\\%s" % (sub, name), 200):
                    vals[n.lower()] = d
                loc = str(vals.get("installlocation") or "").strip().strip('"')
                us = str(vals.get("uninstallstring") or "").strip()
                dn = str(vals.get("displayname") or name)
                why = ""
                # MSI 管理的记录一律不碰：删掉 `Uninstall\{GUID}` 会让 MSI 数据库
                # 对不上（程序再也无法修复/卸载），而它本来就由 MSI 自己维护。
                msi = (str(vals.get("windowsinstaller") or "").strip() == "1"
                       or "msiexec" in us.lower())
                if not msi:
                    if loc and _reg_missing(loc):
                        why = "安装目录已不存在：%s" % loc[:56]
                    elif us:
                        exe, _a = parse_uninstall_cmd(us)
                        if exe and os.path.isabs(exe) and _reg_missing(exe):
                            why = "卸载程序已不存在：%s" % exe[:56]
                if why:
                    out.append({"kind": "invalid_installer", "hive": hive,
                                "path": "\\%s\\%s" % (sub, name), "value": "",
                                "weak": True,
                                "why": "已装程序「%s」%s" % (dn[:36], why)})
                if len(out) >= limit:
                    return out
    return out


def _reg_scan_service(limit):
    """服务镜像文件不存在。weak：删服务记录会影响系统行为，默认不勾。"""
    out = []
    base = r"SYSTEM\CurrentControlSet\Services"
    for name in _subkeys("HKLM", base, 2000):
        for vn, _t, vd in _reg_values("HKLM", "%s\\%s" % (base, name), 40):
            if vn != "ImagePath":
                continue
            exe = _svc_exe(vd)
            if exe and _reg_missing(exe):
                out.append({"kind": "invalid_service", "hive": "HKLM",
                            "path": "\\%s\\%s" % (base, name), "value": "",
                            "weak": True,
                            "why": "服务「%s」的镜像文件不存在：%s"
                                   % (name[:28], exe[:56])})
            break
        if len(out) >= limit:
            break
    return out


def _reg_scan_firewall(limit):
    """防火墙规则里的 App= 路径不存在。weak：实测一台机器能扫出几百条。"""
    out = []
    fw = (r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters"
          r"\FirewallPolicy\FirewallRules")
    for rn, _rt, rd in _reg_values("HKLM", fw, 3000):
        if not isinstance(rd, str) or "App=" not in rd:
            continue
        try:
            app = rd.split("App=", 1)[1].split(";", 1)[0].strip().strip('"')
        except IndexError:
            continue
        if not app or not ("\\" in app or ":" in app):
            continue
        p = os.path.expandvars(app)
        if "%" in p:
            continue
        try:
            if os.path.exists(p):
                continue
        except OSError:
            continue
        out.append({"kind": "invalid_firewall", "hive": "HKLM",
                    "path": "\\" + fw, "value": rn, "weak": True,
                    "why": "防火墙规则引用的程序不存在：%s" % p[:60]})
        if len(out) >= limit:
            break
    return out


def _reg_scan_muicache(limit):
    """MUI 缓存：值名形如 `C:\\...\\foo.exe.ApplicationCompany`，程序没了就该清。
    weak：纯显示名缓存，删了顶多让「应用和功能」里短暂显示成路径。"""
    out = []
    key = (r"Software\Classes\Local Settings\Software\Microsoft\Windows"
           r"\Shell\MuiCache")
    for vn, _t, _vd in _reg_values("HKCU", key, 4000):
        p = str(vn or "")
        low = p.lower()
        if not (low.endswith(".exe.applicationcompany")
                or low.endswith(".exe.friendlyappname")):
            continue
        exe = p.rsplit(".", 1)[0]
        if _reg_missing(exe):
            out.append({"kind": "invalid_muicache", "hive": "HKCU",
                        "path": "\\" + key, "value": vn, "weak": True,
                        "why": "显示名缓存指向的程序不存在：%s" % exe[:56]})
        if len(out) >= limit:
            break
    return out


def _reg_scan_autostart(limit, _ext_cap=None):
    """Run/RunOnce 以外的自启动位置 —— 这些地方常年被忽略，恰恰是残留高发区。
    """
    out = []
    winnt = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    locs = (
        ("HKLM", winnt + r"\Winlogon", ("Userinit", "Shell", "AppSetup")),
        ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Winlogon",
         ("Userinit", "Shell", "AppSetup")),
        ("HKLM", winnt + r"\Windows", ("AppInit_DLLs", "Load", "Run")),
        ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Windows",
         ("AppInit_DLLs", "Load", "Run")),
        ("HKCU", winnt + r"\Windows", ("Load", "Run")),
        ("HKLM", r"SYSTEM\CurrentControlSet\Control\Session Manager", ("BootExecute",)),
        ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer\Run", None),
        ("HKCU", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer\Run", None),
    )
    for hive, key, names in locs:
        for vn, _t, vd in _reg_values(hive, key, 40):
            if names is not None and vn not in names:
                continue
            # BootExecute 是 MULTI_SZ（列表）
            items = vd if isinstance(vd, (list, tuple)) else [vd]
            for raw in items:
                s = str(raw or "").strip()
                if not s or "%" in s:
                    continue
                for part in s.split(","):
                    exe, _a = parse_uninstall_cmd(part.strip())
                    if not exe:
                        continue
                    p = _reg_exe_only(part.strip()) or exe
                    if os.path.isabs(p) and _reg_missing(p):
                        out.append({"kind": "invalid_autostart", "hive": hive,
                                    "path": "\\%s" % key,
                                    "value": vn if len(items) == 1 else "",
                                    "weak": False,
                                    "why": "自启动位置「%s\\%s」指向的文件不存在：%s"
                                           % (key.rsplit("\\", 1)[-1], vn, p[:52])})
            if len(out) >= limit:
                return out
    return out


def _reg_scan_com_cat(limit, _ext_cap=None, clsid_cap=20000):
    """组件类别（Component Categories）：两个方向都查。
    ⚠️ 方向 ② 的 `HKCR\\CLSID` 遍历**必须**和 `_reg_scan_com` 同口径（都走
    `clsid_cap`）。这里以前硬编码 `400`，本机 CLSID 有 11799 个 → 只看了
    3.4%，用户看到「无效的组件类别只有 12 项」以为扫描器不干活，实际是
    遍历被写死截断了（同一个键的两条遍历口子差 30 倍，纯属当初写漏）。

    """
    out = []
    base = "Component Categories"
    for cat in _subkeys("HKCR", base, 400):
        for vn, _t, vd in _reg_values("HKCR", "%s\\%s" % (base, cat), 300):
            if vn in ("", "CATID"):
                continue
            v = str(vd or "").strip()
            if v.startswith("{") and not _key_exists("HKCR", "Interface\\%s" % v):
                out.append({"kind": "invalid_com_cat", "hive": "HKCR",
                            "path": "\\%s\\%s" % (base, cat), "value": vn,
                            "why": "组件类别登记的接口不存在：%s" % v})
            if len(out) >= limit:
                return out
    for clsid in _subkeys("HKCR", "CLSID", clsid_cap):
        sub = "CLSID\\%s\\Implemented Categories" % clsid
        for cat in _subkeys("HKCR", sub, 40):
            if not _key_exists("HKCR", "%s\\%s" % (base, cat)):
                # weak：本机实测 `{000C0118-...}`（CATID_Control）这类标准类别
                # 不在 Component Categories 里，「声明了但没登记」未必是残留
                out.append({"kind": "invalid_com_cat", "hive": "HKCR",
                            "path": "\\%s" % sub, "value": "", "weak": True,
                            "why": "COM 类声明的组件类别没登记：%s（可能只是系统"
                                   "类别没写在注册表里）" % cat})
            if len(out) >= limit:
                return out
    return out


# 协议处理器的判定：HKCR 根下**不以 . 开头**、且带 `URL Protocol` 子键的项
def _reg_scan_protocol(limit, ext_cap=None):
    out = []
    for name in _hkcr_root_names(ext_cap or 20000):
        if name.startswith(".") or name.lower() in _NOT_A_PROTOCOL:
            continue
        if not _key_exists("HKCR", "%s\\URL Protocol" % name):
            continue                      # 不是协议处理器
        for vn, _t, vd in _reg_values("HKCR", "%s\\shell\\open\\command" % name, 2,
                                      only_default=True):
            if vn != "":
                continue
            cz = str(vd or "").strip()
            exe = _reg_exe_only(cz)
            if exe and os.path.isabs(exe) and _reg_missing(exe):
                out.append({"kind": "invalid_protocol", "hive": "HKCR",
                            "path": "\\%s\\shell\\open\\command" % name, "value": "",
                            "weak": False,
                            "why": "协议 %s:// 指向的程序已不存在：%s"
                                   % (name, exe[:52])})
            break
        if len(out) >= limit:
            return out
    return out


_NOT_A_PROTOCOL = {"clsid", "appid", "interface", "typelib", "component categories",
                   "directory", "drive", "folder", "help", "mime", "wow6432node",
                   "installer", "licenses", "local settings", "applications"}


def _reg_scan_history(limit, _ext_cap=None):
    """历史记录：运行框（RunMRU）、地址栏（TypedPaths）里指向已不存在文件的项。"""
    out = []
    locs = (
        ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\RunMRU",
         "「运行」记录"),
        ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\TypedPaths",
         "地址栏记录"),
    )
    for hive, key, who in locs:
        for vn, _t, vd in _reg_values(hive, key, 200):
            if vn.lower() in ("mrulist", ""):
                continue
            s = str(vd or "").strip()
            if not s or "%" in s:
                continue
            p = _reg_exe_only(s) or s
            if os.path.isabs(p) and _reg_missing(p):
                out.append({"kind": "invalid_history", "hive": hive,
                            "path": "\\%s" % key, "value": vn, "weak": True,
                            "why": "%s 指向的文件已不存在：%s" % (who, p[:52])})
            if len(out) >= limit:
                return out
    return out


# HKCR\Interface 子键枚举上限：2027-01-01 实测本机 30093 个，原写死 30000 会漏读
# 93+ 个（扫描 stats 里报 enum_trunc）。提到 50000 留余量；改常量不再散落魔数。
_REG_INTERFACE_CAP = 50000


def _reg_scan_interface(limit, _ext_cap=None):
    """COM 接口：`HKCR\\Interface\\{IID}\\ProxyStubClsid32` 指向的类不存在。
    3 万+ 项，**默认不勾**（慢）。"""
    out = []
    for iid in _subkeys("HKCR", "Interface", _REG_INTERFACE_CAP):
        for sub in ("ProxyStubClsid32", "ProxyStubClsid"):
            for vn, _t, vd in _reg_values("HKCR", "Interface\\%s\\%s" % (iid, sub), 2,
                                          only_default=True):
                if vn != "":
                    continue
                tgt = str(vd or "").strip().strip("{}")
                if tgt and not _key_exists("HKCR", "CLSID\\{%s}" % tgt):
                    out.append({"kind": "invalid_interface", "hive": "HKCR",
                                "path": "\\Interface\\%s\\%s" % (iid, sub),
                                "value": "", "weak": True,
                                "why": "接口的代理存根类不存在：{%s}" % tgt})
                break
        if len(out) >= limit:
            return out
    return out


def registry_issues_scan(kinds=None, clsid_cap=20000, ext_cap=20000, cap=6000,
                         per_cat=400, should_stop=None, stats=None):
    """按**小类**扫描注册表里的无效引用。只读。
    ⚠️ `per_cat <= 0` 表示**不限**（选了某一类就该看到它的全部，而不是被 400 截掉）；
       `cap <= 0` 同理表示全局不限。
    ⚠️ `stats`（可选 dict 出参）回填「读没读全」的实情 —— 截断了就如实说：
       per_cat / unlimited / cap / total / shown / truncated /
       capped_cats（正好卡在上限的分类）/ enum_trunc（枚举阶段被截断的位置）/
       skipped_cats（本次没勾选的分类，界面用来说明「这些项不在结果里」）

    """
    lim = per_cat if isinstance(per_cat, int) and per_cat > 0 else 0
    eff = lim or 10 ** 9                     # 不限 = 给个永远达不到的上限
    cap_eff = cap if isinstance(cap, int) and cap > 0 else 10 ** 9
    _SCAN_TRUNC.clear()                      # 只记本次扫描的枚举截断
    want = [k for k in (kinds or []) if k in REG_CAT_NAMES] or list(REG_CAT_NAMES)
    com = None                       # COM 那一遍遍历同时产两类，只跑一次
    out = []
    capped = {}
    for cat in want:
        if should_stop is not None and should_stop():
            break                    # 用户点了「暂停扫描」→ 保留已扫到的，立即收工
        try:
            if cat in ("com_server", "com_ref"):
                if com is None:
                    com = _reg_scan_com(clsid_cap, eff)
                items = com[0] if cat == "com_server" else com[1]
            elif cat == "filetype":
                items = _reg_scan_filetype(ext_cap, eff)
            elif cat == "protocol":
                items = _reg_scan_protocol(eff, ext_cap)
            elif cat == "com_cat":
                # 与 com_server / com_ref 同口径：HKCR\CLSID 遍历一律用 clsid_cap。
                # 让 `_REG_SCANNERS[cat](eff)` 走默认值也行，但那样这个分类就
                # 变成「唯一一条不认 UI 传参」的路径 —— 口径分叉比省一行更贵。
                items = _reg_scan_com_cat(eff, clsid_cap=clsid_cap)
            else:
                items = _REG_SCANNERS[cat](eff)
        except KeyError:
            continue
        except Exception:
            items = []               # 单个分类出错不影响其它分类
        if lim and len(items) >= lim:
            # 正好等于上限 → 极可能被截断（也可能恰好这么多，所以文案写「只多不少」）
            capped[cat] = len(items)
        for x in items:
            x["cat"] = cat
            x.setdefault("weak", cat in REG_CAT_WEAK or bool(x.get("weak")))
            out.append(x)
    # 管理员下顺手标出「受系统保护、删不掉」的项（TrustedInstaller 保护的 CLSID 等）：
    # 界面默认不勾、清理时直接跳过，不再让用户点了以后看到一堆「删除失败」。
    # 非管理员不标（那时 denied 只代表「没提权」，区分不了）。
    if is_admin():
        for x in out:
            if x.get("protected"):
                continue
            try:
                hv = x.get("hive") or ""
                if reg_can_write(hv, (x.get("path") or "").lstrip("\\"),
                                 x.get("value") or "") == "denied":
                    x["protected"] = True
            except Exception:
                pass
    total = len(out)
    final = out[:cap_eff]
    if stats is not None:
        stats.clear()
        stats.update({"per_cat": per_cat, "unlimited": lim == 0,
                      "cap": cap, "total": total, "shown": len(final),
                      "truncated": total > len(final),
                      "capped_cats": dict(capped),
                      "enum_trunc": [dict(x) for x in _SCAN_TRUNC],
                      # 本次**没勾选**的分类 —— 界面要靠它如实说出
                      # 「还有 N 类没算进这 M 项里」，否则用户只会
                      # 看到 90 项，以为扫描器漏扫了（真实反馈过）。
                      "skipped_cats": [c for c in REG_CAT_NAMES if c not in want]})
    return final


_REG_SCANNERS = {
    "shellex": _reg_scan_shellex,
    "apppath": _reg_scan_apppath,
    "sound": _reg_scan_sound,
    "font": _reg_scan_font,
    "shareddll": _reg_scan_shareddll,
    "startup": _reg_scan_startup,
    "autostart": _reg_scan_autostart,
    # ⚠️ 这里**故意没有** "com_cat"：它需要 `clsid_cap` 参数，由
    # `registry_issues_scan` 里的显式分支调用。放进这张表就会退化成
    # 「永远用默认 20000、不认调用方传入值」的第二条口径。
    "com_interface": _reg_scan_interface,
    "history": _reg_scan_history,
    "installer": _reg_scan_installer,
    "service": _reg_scan_service,
    "firewall": _reg_scan_firewall,
    "muicache": _reg_scan_muicache,
}


def registry_issue_stats(issues):
    """按分类汇总 (分类 id, 中文名, 条数, 其中可勾选条数)，按条数降序。"""
    cnt = {}
    for x in issues or []:
        c = x.get("cat") or "other"
        e = cnt.setdefault(c, [0, 0])
        e[0] += 1
        if not x.get("weak") and not x.get("protected"):
            e[1] += 1
    rows = [(c, REG_CAT_NAMES.get(c, c), v[0], v[1]) for c, v in cnt.items()]
    rows.sort(key=lambda r: -r[2])
    return rows








































def _is_system_clsid(clsid):
    """处理器 CLSID 是否属于 Windows 自带（InprocServer32 在 system32 下）。"""
    if not clsid:
        return True
    for vn, _vt, vd in _reg_values("HKCR", "CLSID\\%s\\InprocServer32" % clsid, 2,
                                   only_default=True):
        if vn == "" and str(vd).lower().startswith(_WINROOT):
            return True
    return False


def context_menu_list(cap=500, show_system=False):
    """列出右键菜单（扩展）项。第三方与系统自带分开标记 —— 禁系统的没意义。"""
    out = []
    for scope, sub in CM_SCOPES:
        for nm in _subkeys("HKCR", sub, 300):
            p = "\\%s\\%s" % (sub, nm)
            disp, clsid = "", ""
            for vn, _vt, vd in _reg_values("HKCR", p, 4):
                if vn == "":
                    # shellex 项的默认值既是显示名来源，**也常是处理器 CLSID**
                    # （如 7-Zip 的 {23170F69-…}）—— 两个都要认，别写成 if/elif
                    disp = str(vd).strip()
                    if disp.startswith("{"):
                        clsid = disp
                elif isinstance(vd, str) and vd.strip().startswith("{"):
                    clsid = vd.strip()
            if _key_exists("HKCU", CM_STORE + "\\" + scope + "\\" + nm):
                continue                       # 已被本工具禁用，不重复列
            sysflag = _is_system_clsid(clsid)
            if sysflag and not show_system:
                continue
            out.append({"scope": scope, "name": nm, "display": disp or nm,
                        "clsid": clsid, "system": sysflag, "path": p})
            if len(out) >= cap:
                return out
    return out


def _copy_key(src_root, src_sub, dst_root, dst_sub):
    """递归复制一个注册表键（禁用右键菜单时用）。"""
    import winreg as _w
    with _w.OpenKey(src_root, src_sub, 0, _w.KEY_READ) as k:
        vals = [(_w.EnumValue(k, i), _w.QueryInfoKey(k)[1]) for i in range(_w.QueryInfoKey(k)[1])]
        subs = [_w.EnumKey(k, i) for i in range(_w.QueryInfoKey(k)[0])]
    with _w.CreateKeyEx(dst_root, dst_sub, 0, _w.KEY_ALL_ACCESS) as dk:
        for (name, data, typ), _n in vals:
            _w.SetValueEx(dk, name, 0, typ, data)
    for s in subs:
        _copy_key(src_root, src_sub + "\\" + s, dst_root, dst_sub + "\\" + s)


def _cm_records():
    try:
        with open(CM_RECORD, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []




def context_menu_disabled_list():
    """已禁用的菜单项（从 HKCU 备份区读）。"""
    out = []
    for scope in (s[0] for s in CM_SCOPES):
        for nm in _subkeys("HKCU", CM_STORE + "\\" + scope, 200):
            disp = nm
            for vn, _vt, vd in _reg_values("HKCU", CM_STORE + "\\%s\\%s" % (scope, nm), 4,
                                           only_default=True):
                if vn == "" and isinstance(vd, str) and vd.strip():
                    disp = vd.strip()
                    break
            out.append({"scope": scope, "name": nm, "display": disp})
    return out






def _shell_scope_sub(raw_scope):
    """shell 作用域在 HKCU / HKLM 下都挂在 `Software\\Classes\\` 前缀。"""
    return r"Software\Classes\\" + raw_scope


def _reg_rename(hive, src_sub, dst_sub):
    """注册表键改名（复制 + 删原键），目标已存在则拒绝。"""
    root = _HIVE_KEYS.get(hive)
    if root is None:
        return False
    if not _key_exists(hive, src_sub) or _key_exists(hive, dst_sub):
        return False
    _copy_key(root, src_sub, root, dst_sub)
    if not _key_exists(hive, dst_sub):
        return False
    _delete_tree(root, src_sub)
    return not _key_exists(hive, src_sub)


def context_shell_list(cap=800, show_system=False):
    """枚举 shell 动词（HKCU+HKLM 双 hive），标注 hive/system/disabled。"""
    out = []
    for hive in ("HKCU", "HKLM"):
        for skey, slabel, raw in SHELL_SCOPES:
            base = _shell_scope_sub(raw)
            for verb in _subkeys(hive, base, 400):
                sysflag = (hive == "HKLM")
                if sysflag and not show_system:
                    continue
                sub = base + "\\" + verb
                disp, cmd = verb, ""
                for vn, _vt, vd in _reg_values(hive, sub, 8):
                    if vn == "" and isinstance(vd, str) and vd.strip():
                        disp = vd.strip()
                for vn, _vt, vd in _reg_values(hive, sub + "\\command", 8):
                    if vn == "" and isinstance(vd, str) and vd.strip():
                        cmd = vd.strip()
                        break
                out.append({"type": "shell", "hive": hive, "scope": skey,
                            "scope_label": slabel, "sub": base, "name": verb,
                            "display": disp, "command": cmd, "system": sysflag,
                            "disabled": verb.endswith(SHELL_SUFFIX)})
                if len(out) >= cap:
                    return out
    return out






def context_sendto_list(cap=300):
    """枚举两个 SendTo 目录（%APPDATA%、%ProgramData%）的 .lnk。"""
    out = []
    for label, d in SENDTO_DIRS:
        if not d or not os.path.isdir(d):
            continue
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for nm in names:
            fp = os.path.join(d, nm)
            if os.path.isdir(fp) and nm == SENDTO_DISABLED:
                try:
                    for nm2 in sorted(os.listdir(fp)):
                        if nm2.lower().endswith(".lnk"):
                            out.append({"type": "sendto", "dir": d, "name": nm2,
                                        "path": os.path.join(fp, nm2),
                                        "scope": label, "disabled": True})
                            if len(out) >= cap:
                                return out
                except OSError:
                    continue
            elif nm.lower().endswith(".lnk"):
                out.append({"type": "sendto", "dir": d, "name": nm,
                            "path": fp, "scope": label, "disabled": False})
                if len(out) >= cap:
                    return out
    return out[:cap]




def context_openwith_list(cap=800):
    """列出 `FileExts` 下各扩展名的 OpenWithList / OpenWithProgids（只读）。"""
    out = []
    for hive in ("HKCU", "HKLM"):
        for ext in _subkeys(hive, OPENWITH_SUB, 400):
            ext_sub = OPENWITH_SUB + "\\" + ext
            for nm in _subkeys(hive, ext_sub + "\\OpenWithList", 60):
                if nm == "MRUList":
                    continue
                out.append({"type": "openwith", "hive": hive, "ext": ext,
                            "kind": "openwith", "name": nm, "display": nm,
                            "scope": ext, "path": ext_sub + "\\OpenWithList\\" + nm,
                            "disabled": False})
                if len(out) >= cap:
                    return out
            for nm, _t, _d in _reg_values(hive, ext_sub + "\\OpenWithProgids", 60):
                if not nm:
                    continue
                out.append({"type": "openwith", "hive": hive, "ext": ext,
                            "kind": "progid", "name": nm, "display": nm,
                            "scope": ext, "path": ext_sub + "\\OpenWithProgids",
                            "disabled": False})
                if len(out) >= cap:
                    return out
    return out








# 快捷方式：批量读 .lnk（COM）→ 找失效项 → 猜新目标重建
def _shortcut_roots():
    up = os.environ.get("USERPROFILE", "")
    out = []
    for nm, sub in (("Desktop", known_folder("Desktop") or os.path.join(up, "Desktop")),
                    ("StartMenu", os.path.join(up, r"AppData\Roaming\Microsoft\Windows\Start Menu")),
                    ("CommonStart", os.path.join(os.environ.get("ProgramData", ""),
                                                 r"Microsoft\Windows\Start Menu"))):
        if sub and os.path.isdir(sub):
            out.append((nm, sub))
    return out


_LNK_READ_PS = (
    "$sh = New-Object -ComObject WScript.Shell; $r = @();"
    "Get-ChildItem -Path @(%s) -Filter *.lnk -Recurse -ErrorAction SilentlyContinue | ForEach-Object {"
    "  try { $l = $sh.CreateShortcut($_.FullName);"
    "    $r += [PSCustomObject]@{ P=$_.FullName; T=$l.TargetPath; A=$l.Arguments; W=$l.WorkingDirectory }"
    "  } catch {} };"
    "if ($r.Count -gt 0) { ConvertTo-Json -InputObject $r -Compress } else { '[]' }")


def shortcut_scan(cap=600):
    """扫描快捷方式并标出失效项（目标可执行文件不存在）。只读。"""
    roots = _shortcut_roots()
    if not roots:
        return []
    paths = ",".join("'%s'" % p.replace("'", "''") for _n, p in roots)
    rc, out = ps(_LNK_READ_PS % paths, timeout=120)
    items = []
    txt = (out or "").strip()
    if txt and txt not in ("[]", ""):
        try:
            data = json.loads(txt)
            if isinstance(data, dict):
                data = [data]
            for it in data:
                tgt = (it.get("T") or "").strip()
                if not tgt:
                    continue
                p = os.path.expandvars(tgt)
                ok = os.path.exists(p)
                items.append({"path": it.get("P") or "", "target": tgt,
                              "args": it.get("A") or "", "ok": ok,
                              "why": "" if ok else "目标不存在：%s" % tgt})
        except ValueError:
            return []
    return items[:cap]




# 批次 C：程序组件 / 浏览器扩展 / 还原点 / 文件校验
#
# 铁律延续：扫描只读；写操作一律先备份；系统自带组件默认不提供禁用。
_COM_SYSTEM_MARKERS = ("microsoft", "windows", "system32", "syswow64",
                       "winsxs", "windowsapps", "common files")


def _is_system_component(impl_path):
    """组件的 InprocServer32 / LocalServer32 路径是否落在系统目录 → 系统自带。"""
    p = (impl_path or "").strip().strip('"')
    if not p:
        return True                      # 没有实现路径 = 残缺项，当系统项处理
    p = os.path.expandvars(p)
    low = p.lower()
    if not os.path.isabs(low):
        low = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                           "System32", low).lower()
    return any(m in low for m in _COM_SYSTEM_MARKERS)




def list_components(cap=1200, include_system=False, need_impl=True):
    """枚举注册的 COM/ActiveX 组件。只读。
    """
    out, seen = [], set()
    for root in _CLSID_ROOTS:
        for clsid in _subkeys("HKCR", root, cap):
            if clsid in seen:
                continue
            seen.add(clsid)
            base = "%s\\%s" % (root, clsid)
            vals = _reg_values("HKCR", base, 12)
            name = ""
            for vn, _vt, vd in vals:
                if vn == "" and isinstance(vd, str) and vd.strip():
                    name = vd.strip()
                    break
            impl, kind = "", ""
            for sub, tag in (("InprocServer32", "inproc"), ("LocalServer32", "local")):
                # 只要默认值 → only_default=True：cap=4 时若默认值排在第 5 位
                # 之后就读不到，表现是「COM 组件显示无名」，用户查不出来。
                vv = _reg_values("HKCR", base + "\\" + sub, 4, only_default=True)
                d = next((str(v[2]) for v in vv if v[0] == ""), "")
                if d:
                    impl, kind = d.strip().strip('"'), tag
                    break
            if need_impl and not impl:
                continue                   # 只要能加载的组件
            issys = _is_system_component(impl)
            if issys and not include_system:
                continue
            out.append({"clsid": clsid, "name": name or "(无名称) " + clsid[:8],
                        "impl": impl, "kind": kind, "sys": issys,
                        "risk": (not impl)})
            if len(out) >= cap:
                return out
    out.sort(key=lambda x: (x["sys"], -x["risk"], x["name"].lower()))
    return out






# 浏览器扩展
#
#   启用状态看 Preferences 的 extensions.settings[eid].state；
# Firefox：Profiles\<p>\extensions.json。
#
# ⚠️ **只读不改**：Chromium 的 Secure Preferences 带哈希校验，直接改状态会被
#   浏览器立刻还原；真要停用应该删扩展目录（会丢扩展数据）或在浏览器里关。
#   所以这里只提供清单、权限、所在目录与跳转。
_BROWSER_PROFILES = {
    "chrome": ("Google\\Chrome\\User Data", "Chrome"),
    "edge": ("Microsoft\\Edge\\User Data", "Edge"),
    "brave": ("BraveSoftware\\Brave-Browser\\User Data", "Brave"),
    "vivaldi": ("Vivaldi\\User Data", "Vivaldi"),
    "opera": ("Opera Software\\Opera Stable", "Opera"),
    "firefox": ("Mozilla\\Firefox\\Profiles", "Firefox"),
    "chromium": ("Chromium\\User Data", "Chromium"),
}


def list_browser_extensions(cap=400):
    """列出各浏览器的扩展 / 附加组件（只读）。"""
    lad = os.environ.get("LOCALAPPDATA", "")
    out = []
    if not lad:
        return out
    for bid, (rel, label) in _BROWSER_PROFILES.items():
        base = os.path.join(lad, rel)
        if not os.path.isdir(base):
            continue
        if bid == "firefox":
            out += _firefox_addons(base, label)
            continue
        try:
            profiles = [p for p in os.listdir(base)
                        if p == "Default" or p.startswith("Profile ")]
        except OSError:
            continue
        for prof in profiles:
            extdir = os.path.join(base, prof, "Extensions")
            if not os.path.isdir(extdir):
                continue
            try:
                ids = sorted(os.listdir(extdir))
            except OSError:
                continue
            for eid in ids:
                ed = os.path.join(extdir, eid)
                if not os.path.isdir(ed):
                    continue
                try:
                    vers = [v for v in sorted(os.listdir(ed))
                            if os.path.isdir(os.path.join(ed, v))]
                except OSError:
                    continue
                man = None
                for v in reversed(vers):
                    p = os.path.join(ed, v, "manifest.json")
                    if os.path.isfile(p):
                        man = p
                        break
                info = _read_manifest(man) or {}
                out.append({
                    "browser": label, "id": eid,
                    "name": info.get("name") or eid[:12],
                    "version": info.get("version") or (vers[-1] if vers else ""),
                    "desc": (info.get("description") or "")[:120],
                    "perm": info.get("perms") or [],
                    "path": os.path.dirname(man) if man else ed,
                    "size": dir_size(ed, cap=200 * 1024 * 1024)[0] if man else 0,
                    "enabled": _chromium_ext_enabled(base, prof, eid),
                    "kind": "扩展"})
                if len(out) >= cap:
                    return out
    return out


def _read_manifest(path):
    if not path or not os.path.isfile(path):
        return None
    try:
        import json as _json
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            d = _json.load(f)
        # manifest 里的 name/description 常常是 __MSG_xxx__ 占位符，
        # 真实文案在 _locales\<lang>\messages.json 里 —— 不解析就会显示一串
        # __MSG_web2pdfExtnName__ 给用户看。
        loc = _manifest_locale(d, os.path.dirname(path))
        perms = list(d.get("permissions") or [])
        perms += list(d.get("host_permissions") or [])
        return {"name": _msgt(d, "name", loc),
                "version": d.get("version") or "",
                "description": _msgt(d, "description", loc),
                "perms": [str(x)[:40] for x in perms][:8]}
    except Exception:
        return None


def _manifest_locale(d, extdir):
    """按 default_locale → zh_CN → en 顺序找 messages.json（找不到返回 {}）。"""
    import json as _json
    order = []
    dl = ((d.get("default_locale") or "").replace("-", "_"))
    if dl:
        order.append(dl)
    order += ["zh_CN", "zh_TW", "en", "en_US"]
    for lang in order:
        p = os.path.join(extdir, "_locales", lang, "messages.json")
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    return _json.load(f) or {}
            except Exception:
                continue
    return {}


def _msgt(d, field, loc):
    """取 manifest 的 name/description，遇到 __MSG_xxx__ 去 messages.json 查。"""
    v = d.get(field)
    if not isinstance(v, str):
        return ""
    m = re.match(r"^__MSG_(.+)__$", v.strip())
    if m:
        e = (loc.get(m.group(1)) or {})
        msg = e.get("message") if isinstance(e, dict) else e
        return str(msg or "").strip() or v
    return v.strip()


def _chromium_ext_enabled(base, prof, eid):
    """Chromium 系：读 Preferences 里 extensions.settings[eid].state（1=启用）。
    """
    import json as _json
    for fn in ("Preferences", "Secure Preferences"):
        p = os.path.join(base, prof, fn)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                d = _json.load(f)
            st = ((d.get("extensions") or {}).get("settings") or {}).get(eid)
            if isinstance(st, dict) and "state" in st:
                return int(st["state"]) == 1
        except Exception:
            continue
    return None


def _firefox_addons(base, label):
    """Firefox 用 extensions.json（扁平结构，addons 数组）。"""
    out = []
    try:
        profs = os.listdir(base)
    except OSError:
        return out
    for prof in profs:
        p = os.path.join(base, prof, "extensions.json")
        if not os.path.isfile(p):
            continue
        try:
            import json as _json
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                d = _json.load(f)
        except Exception:
            continue
        for a in (d.get("addons") or []):
            if not a.get("id"):
                continue
            loc = a.get("defaultLocale") or {}
            out.append({"browser": label, "id": a["id"],
                        "name": loc.get("name") or a["id"][:12],
                        "version": a.get("version") or "",
                        "desc": (loc.get("description") or "")[:120],
                        "perm": [], "path": "", "size": 0,
                        "enabled": bool(a.get("active", True)),
                        "kind": "附加组件"})
    return out












def _rp_fmt_when(raw):
    """WMI 的 CreationTime（`20261231103125.288092-000`）→ `2026-12-31 10:31:25`。
    解析不了就原样返回（不编时间）。"""
    s = str(raw or "").strip()
    m = re.match(r"^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})", s)
    if m:
        return "%s-%s-%s %s:%s:%s" % m.groups()
    return s


def list_restore_points():
    """列出系统还原点（只读）。失败返回 []。

    · `when`：给人看的时间（由 WMI 的 `YYYYMMDDHHMMSS.mmmmmm-000` 解析而来）；
    · 排序按**数值序号倒序**（最新在前）—— 早先按字符串排，`"9" > "247"`，
      两位/三位序号混着时会把旧点当「最新」（2026-12-31 截图里 #247 才是最新）。
    """
    rc, out = ps("Get-ComputerRestorePoint | ForEach-Object { "
                 "'{0}|||{1}|||{2}|||{3}' -f $_.SequenceNumber,$_.Description,"
                 "$_.RestorePointType,$_.CreationTime }", timeout=90)
    res = []
    for line in (out or "").splitlines():
        p = line.strip().split("|||")
        if len(p) < 4 or not p[0]:
            continue
        raw = p[3].strip()
        m = re.search(r"(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})", raw)
        if m:
            stamp = "%04d%02d%02d" % (int(m.group(1)), int(m.group(2)),
                                      int(m.group(3)))
        else:
            m2 = re.match(r"^(\d{4})(\d{2})(\d{2})", raw)
            stamp = ("%s%s%s" % m2.groups()) if m2 else ""
        res.append({"seq": p[0], "desc": p[1] or "(无描述)",
                    "type": {"0": "安装", "1": "系统", "2": "应用",
                             "12": "安装"}.get(p[2].strip(), p[2]),
                    "date": stamp, "raw_date": raw, "when": _rp_fmt_when(raw)})
    res.sort(key=lambda x: int(x["seq"]) if str(x["seq"]).isdigit() else -1,
             reverse=True)
    return res


# ---- 自动还原点合并（2026-12-31）----
# 问题：系统优化每点一次「应用所选」都调一次 Checkpoint-Computer；本机
# `SystemRestorePointCreationFrequency=0` 时 Windows 不限制频率 → 调几个
# 大功能就刷出一串还原点（用户实机反馈）。
# 规则：**自动调用 24 小时内只建 1 个**，之后的自动调用直接沿用上次那个；
# 手动「新建还原点」传 force=True 强制新建（并成为新的沿用锚点）。
_RP_META = os.path.join(DATA, "restore_point_meta.json")
_RP_REUSE_SEC = 24 * 3600


def _rp_meta_read():
    try:
        with open(_RP_META, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _rp_meta_write(d):
    try:
        os.makedirs(os.path.dirname(_RP_META), exist_ok=True)
        with open(_RP_META, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
    except OSError:
        pass                 # 刻意静默：记录失败只影响下次能否复用，不影响本次


def _rp_exists(seq):
    """还原点 `seq` 是否还在：True / False / None（读不到，不确定）。"""
    try:
        n = int(seq)
    except (TypeError, ValueError):
        return False
    st, _why = _rp_run(
        "$ErrorActionPreference='Stop';"
        "try {"
        "  $rp = @(Get-ComputerRestorePoint -ErrorAction Stop |"
        "         Where-Object { $_.SequenceNumber -eq %d });"
        "  if ($rp) { '%s' } else { '%s' }"
        "} catch { '%s' + $_.Exception.Message }"
        % (n, _SRP_OK, _SRP_NOTFOUND, _SRP_ERR))
    if st == "ok":
        return True
    if st == "notfound":
        return False
    return None


def create_restore_point(desc="WinToolbox 手动还原点", force=False):
    """新建还原点（需管理员 + 系统保护已开启）。失败时把原因如实返回。

    `force=False`（自动调用）：若 24 小时内已创建/记录过还原点、且它还在，
    直接复用、**不再新建**，返回 `{"ok": True, "reused": True, "seq", "time", "msg"}`。
    手动按钮一律传 `force=True` 强制新建。
    """
    if not force:
        meta = _rp_meta_read()
        try:
            age = time.time() - float(meta.get("ts") or 0)
        except (TypeError, ValueError):
            age = -1.0
        seq = str(meta.get("seq") or "")
        if 0 <= age < _RP_REUSE_SEC and _rp_exists(seq) is not False:
            when = meta.get("time") or time.strftime("%Y-%m-%d %H:%M",
                                                     time.localtime(float(meta.get("ts"))))
            return {"ok": True, "reused": True, "seq": seq, "time": when,
                    "msg": "沿用 %s 已创建的还原点（#%s），%d 小时内不重复创建"
                           % (when, seq or "?", _RP_REUSE_SEC // 3600)}
    safe = str(desc).replace("'", "''")        # 描述里带单引号会截断脚本
    st, why = _rp_run(
        "$ErrorActionPreference='Stop';"
        "try {"
        "  Checkpoint-Computer -Description '%s' "
        "-RestorePointType 'APPLICATION_INSTALL' -ErrorAction Stop;"
        "  '%s'"
        "} catch { '%s' + $_.Exception.Message }" % (safe, _SRP_OK, _SRP_ERR))
    if st == "ok":
        # 记下这次建的序号（列表第一条=最新），供 24 小时内的自动调用复用
        seq2 = ""
        try:
            lst = list_restore_points()
            if lst:
                seq2 = str(lst[0].get("seq") or "")
        except Exception:
            pass                 # 刻意静默：记不到序号 → 下次按时间窗复用
        now = time.time()
        _rp_meta_write({"seq": seq2, "ts": now,
                        "time": time.strftime("%Y-%m-%d %H:%M", time.localtime(now)),
                        "desc": str(desc)})
        return {"ok": True, "msg": "已创建还原点", "seq": seq2}
    return {"ok": False,
            "msg": why or "创建失败（需要管理员权限，且系统保护须已开启）"}


def remove_restore_point(seq):
    """删除某个还原点（需管理员），删后回读复核。"""
    try:
        n = int(seq)
    except (TypeError, ValueError):
        return {"ok": False, "msg": "序列号无效"}
    st, why = _rp_run(
        "$ErrorActionPreference='Stop';"
        "try {"
        "  $rp = @(Get-ComputerRestorePoint -ErrorAction Stop |"
        "         Where-Object { $_.SequenceNumber -eq %d });"
        "  if (-not $rp) { '%s' }"
        "  else { foreach ($r in $rp) { $r.Delete() }; '%s' }"
        "} catch { '%s' + $_.Exception.Message }"
        % (n, _SRP_NOTFOUND, _SRP_OK, _SRP_ERR))
    if st == "notfound":
        return {"ok": False,
                "msg": "序列号 %d 已不存在（列表可能已过期，请刷新）" % n}
    if st == "err":
        return {"ok": False,
                "msg": why or "删除失败（需要管理员权限，且系统保护须已开启）"}
    still = any(r["seq"] == str(n) for r in list_restore_points())
    if still:
        # .Delete() 没抛错但东西还在：最典型的是「最早的那个还原点不允许删」
        # （Windows 强制保留一个回滚点），这是系统限制、不是 bug —— 如实说。
        return {"ok": False,
                "msg": "序列号 %d 仍在 —— 最早的那个还原点 Windows 不允许删除"
                       % n}
    return {"ok": True, "msg": "已删除"}


def prune_restore_points(keep=1):
    """清理多余的 Windows 系统还原点：**保留最新 `keep` 个**（默认 1 个，留一个可回滚），
    删除其余。删不掉的（Windows 强制保留最早的还原点 / 需要管理员）逐条如实返回，
    不谎报成功。

    返回 {ok, total, keep, kept:[seq], removed:[seq],
          failed:[{seq,msg}], left:[seq], left_n, msg}
    """
    try:
        keep = max(1, int(keep))
    except (TypeError, ValueError):
        keep = 1
    pts = list_restore_points()
    total = len(pts)
    kept = [p["seq"] for p in pts[:keep]]
    if total <= keep:
        return {"ok": True, "total": total, "keep": keep, "kept": kept,
                "removed": [], "failed": [], "left": kept, "left_n": total,
                "msg": ("只有 %d 个还原点，不需要清理（已保留最新 %d 个）"
                        % (total, total))}
    removed, failed = [], []
    for p in pts[keep:]:
        r = remove_restore_point(p["seq"])
        if r.get("ok"):
            removed.append(p["seq"])
        else:
            failed.append({"seq": p["seq"], "msg": r.get("msg") or "删除失败"})
    left = [p["seq"] for p in list_restore_points()]
    if not removed and not failed:
        msg = "没有可删除的还原点"
    elif not failed:
        msg = ("已删除 %d 个多余还原点，保留最新 #%s（共 %d → %d 个）"
               % (len(removed), kept[0] if kept else "?", total, len(left)))
    else:
        msg = ("已删除 %d 个，保留最新 #%s；%d 个删不掉（多为 Windows 强制保留的最早还原点）：%s"
               % (len(removed), kept[0] if kept else "?", len(failed),
                  "；".join("#%s %s" % (x["seq"], x["msg"][:40]) for x in failed[:3])))
    return {"ok": not failed, "total": total, "keep": keep, "kept": kept,
            "removed": removed, "failed": failed, "left": left,
            "left_n": len(left), "msg": msg}


def _wintrust_types():
    global _WINT_TYPES
    if _WINT_TYPES is not None:
        return _WINT_TYPES
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    class FI(ctypes.Structure):
        _fields_ = [("cbStruct", wintypes.DWORD),
                    ("pcwszFilePath", wintypes.LPCWSTR),
                    ("hFile", wintypes.HANDLE),
                    ("pgKnownSubject", ctypes.c_void_p)]

    class DATA(ctypes.Structure):
        _fields_ = [("cbStruct", wintypes.DWORD),
                    ("pPolicyCallbackData", ctypes.c_void_p),
                    ("pSIPClientData", ctypes.c_void_p),
                    ("dwUIChoice", wintypes.DWORD),
                    ("fdwRevocationChecks", wintypes.DWORD),
                    ("dwUnionChoice", wintypes.DWORD),
                    ("pFile", ctypes.POINTER(FI)),
                    ("dwStateAction", wintypes.DWORD),
                    ("hWVTStateData", wintypes.HANDLE),
                    ("pwszURLReference", wintypes.LPCWSTR),
                    ("dwProvFlags", wintypes.DWORD),
                    ("dwUIContext", wintypes.DWORD),
                    ("pSignatureSettings", ctypes.c_void_p)]
    _WINT_TYPES = (GUID, FI, DATA)
    return _WINT_TYPES


def file_signature(path):
    """校验文件数字签名：返回 (状态, 签名者)。
    """
    if not path or not os.path.isfile(path):
        return "无文件", ""
    try:
        GUID, FI, DATA = _wintrust_types()
        wt = ctypes.WinDLL("wintrust", use_last_error=True)
        wt.WinVerifyTrust.argtypes = [ctypes.c_void_p, ctypes.POINTER(GUID),
                                      ctypes.POINTER(DATA)]
        wt.WinVerifyTrust.restype = ctypes.c_long
    except Exception:
        return "查不了", ""
    # WINTRUST_ACTION_GENERIC_VERIFY_V2
    action = GUID(0x00AAC56B, 0xCD44, 0x11D0,
                  (ctypes.c_ubyte * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2,
                                       0x95, 0xEE))
    fi = FI()
    fi.cbStruct = ctypes.sizeof(FI)
    fi.pcwszFilePath = os.path.abspath(str(path))
    wtd = DATA()
    wtd.cbStruct = ctypes.sizeof(DATA)
    wtd.dwUIChoice = 2                 # WTD_UI_NONE：不弹任何 UI
    wtd.fdwRevocationChecks = 0
    wtd.dwUnionChoice = 1              # WTD_CHOICE_FILE
    wtd.pFile = ctypes.pointer(fi)
    wtd.dwStateAction = 1              # WTD_STATEACTION_VERIFY
    wtd.dwProvFlags = 0x0400           # WTD_REVOCATION_CHECK_NONE（离线可用）
    try:
        rc = wt.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(wtd))
    except Exception:
        return "查不了", ""
    finally:
        try:
            wtd.dwStateAction = 2      # 无论成败都必须 CLOSE，否则状态数据泄漏
            wt.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(wtd))
        except Exception:
            pass
    code = rc & 0xFFFFFFFF
    if code == 0:
        return "已签名", file_publisher(path)
    if code == 0x800B0100:
        return "签名无效", ""          # 有签名但校验不过（被改过/证书已过期）
    if code in (0x800B0001, 0x800B0004):
        return "未签名", ""
    if code == 0x800B0003:
        return "非程序文件", ""        # .txt 之类没有安全数据目录
    if code in (0x800B0109, 0x800B010A, 0x8009202B):
        return "不受信任", ""
    if code == 0x80092012:
        return "证书已过期", ""
    return "查不了", ""


def file_verify(paths, algo="sha256"):
    """本地哈希 + Windows 数字签名状态。只读。"""
    out = []
    for p in (paths or []):
        p = str(p)
        row = {"path": p, "ok": os.path.isfile(p), "hash": "", "size": 0,
               "sign": "无文件", "signer": "", "trusted": None}
        if not row["ok"]:
            out.append(row)
            continue
        try:
            row["size"] = os.path.getsize(p)
        except OSError:
            pass
        row["hash"] = file_hash(p, algo)
        st, signer = file_signature(p)
        row["sign"] = st
        row["signer"] = signer
        row["trusted"] = True if st == "已签名" else (False if st == "签名无效" else None)
        out.append(row)
    return out


# policies  ("managed by your organization")
POLICY_OFFENDERS = [
    (r"HKLM\SOFTWARE\Policies\Microsoft\Windows Defender", "Windows 安全中心显示“由你的组织管理”"),
    (r"HKLM\SOFTWARE\Policies\Microsoft\Windows Defender\SmartScreen", "安全中心 SmartScreen 被接管"),
    (r"HKLM\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate", "Windows 更新显示“某些设置由你的组织管理”"),
    (r"HKLM\SOFTWARE\Policies\Microsoft\Windows\DataCollection", "隐私页遥测项被接管"),
    (r"HKLM\SOFTWARE\Policies\Microsoft\Windows\CloudContent", "建议/推广项被接管"),
    (r"HKLM\SOFTWARE\Policies\Microsoft\Windows\AppPrivacy", "应用权限项被接管"),
    (r"HKLM\SOFTWARE\Policies\Microsoft\MicrosoftEdge", "Edge 显示“由你的组织管理”"),
    (r"HKLM\SOFTWARE\Policies\Microsoft\Edge", "Edge 策略被接管"),
    (r"HKLM\SOFTWARE\Policies\Microsoft\EdgeUpdate", "Edge 更新策略被接管"),
    (r"HKCU\SOFTWARE\Policies\Microsoft\MicrosoftEdge", "Edge 显示“由你的组织管理”"),
    (r"HKCU\SOFTWARE\Policies\Microsoft\Edge", "Edge 策略被接管"),
    (r"HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Associations", "文件类型风险策略被改写"),
    (r"HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Attachments", "下载文件安全策略被改写"),
]

POLICY_EXTRA_VALUES = [
    (r"HKLM\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings", ["PauseUpdatesExpiryTime",
     "PauseFeatureUpdatesStartTime", "PauseFeatureUpdatesEndTime", "PauseQualityUpdatesStartTime",
     "PauseQualityUpdatesEndTime", "PauseUpdatesStartTime", "FlightSettingsMaxPauseDays"],
     "Windows 更新被暂停到 2999 年"),
    (r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer", ["SmartScreenEnabled"],
     "SmartScreen 被关闭"),
]


def enum_values(root, sub):
    out = []
    if winreg is None:
        return out
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_READ) as k:
            n = winreg.QueryInfoKey(k)[1]
            for i in range(n):
                try:
                    nm, v, _ = winreg.EnumValue(k, i)
                    out.append({"name": nm, "value": (v if isinstance(v, (int, str)) else str(v))})
                except OSError:
                    pass
    except OSError:
        pass
    return out


def policies_scan():
    findings = []
    for path, why in POLICY_OFFENDERS:
        hive, sub = split_hive(path)
        root = winreg.HKEY_LOCAL_MACHINE if hive == "HKLM" else winreg.HKEY_CURRENT_USER
        vals = enum_values(root, sub)
        exists = False
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ):
                exists = True
        except OSError:
            exists = False
        if exists or vals:
            findings.append({"path": path, "why": why, "values": vals, "count": len(vals)})
    for path, names, why in POLICY_EXTRA_VALUES:
        present = {}
        for nm in names:
            ex, typ, data = reg_read(path, nm)
            if ex:
                present[nm] = data
        if present:
            findings.append({"path": path, "why": why,
                             "values": [{"name": k, "value": v} for k, v in present.items()],
                             "count": len(present)})
    return findings


def policies_fix(paths):
    """清除策略残留：每个键先 reg export 备份到 registry 备份目录，**备份成功才删**。"""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    results = []
    backups = []
    try:
        os.makedirs(BK_REGISTRY, exist_ok=True)
    except OSError:
        pass
    for p in paths:
        safe = p.replace("\\", "_")
        outfile = os.path.join(BK_REGISTRY, "policy_%s_%s.reg" % (safe, stamp))
        brc, _bout = run(["reg", "export", p, outfile, "/y"])
        if brc != 0 or not os.path.exists(outfile):
            # 备份没成功就绝不删：策略键一删就没法对照原始值还原了
            results.append({"path": p, "ok": False, "backup": None,
                            "why": "备份失败，已跳过（未删除）"})
            continue
        backups.append(outfile)
        rc, out = run(["reg", "delete", p, "/f"])
        results.append({"path": p, "ok": rc == 0, "backup": outfile})
    # 「暂停更新到 2999 年」「SmartScreen 被关闭」这类值不在 Policies 下，
    # 只清**用户真正勾选了的**那些父键 —— 早先无条件全删，等于勾一项清一片。
    want = {str(x).rstrip("\\").lower() for x in (paths or [])}
    for path, names, why in POLICY_EXTRA_VALUES:
        if path.rstrip("\\").lower() not in want:
            continue
        for nm in names:
            run(["reg", "delete", path, "/v", nm, "/f"])
    return {"results": results, "backups": backups, "backup_dir": BACKUP}


# GPU / disk / temperature
def _nvidia_smi():
    """Return list of {index, name, util, temp, clk, mem_clk} per NVIDIA GPU, or [].

    clk = 核心频率(SM clock, MHz)，mem_clk = 显存频率(MHz)；读不到为 None。
    """
    import shutil as _sh

    def _num(s):
        s = (s or "").strip()
        if not s or s.upper() in ("[N/A]", "N/A", "[NOT SUPPORTED]"):
            return None
        try:
            return int(s)
        except (ValueError, TypeError):
            return None

    cand = [r"C:\Windows\System32\nvidia-smi.exe", _sh.which("nvidia-smi")]
    for p in cand:
        if p and os.path.exists(p):
            rc, out = run([p, "--query-gpu=index,name,utilization.gpu,temperature.gpu,"
                              "clocks.sm,clocks.mem",
                           "--format=csv,noheader,nounits"], timeout=10)
            if rc == 0 and out.strip():
                gpus = []
                for line in out.strip().splitlines():
                    parts = line.split(",")
                    if len(parts) < 6:
                        continue
                    try:
                        gpus.append({
                            "index": _num(parts[0]),
                            "name": parts[1].strip(),
                            "util": _num(parts[2]),
                            "temp": _num(parts[3]),
                            "clk": _num(parts[4]),
                            "mem_clk": _num(parts[5]),
                        })
                    except Exception:
                        pass
                return gpus
    return []




def _nvidia_smi_cached():
    with _NV_LOCK:
        now = time.time()
        if _NV_CACHE["v"] is not None and now - _NV_CACHE["t"] < _NV_TTL:
            return _NV_CACHE["v"]
        v = _nvidia_smi()
        _NV_CACHE.update(t=now, v=v)
        return v


# ---- GPU 锁频（nvidia-smi -lgc / -rgc）----
def _nvidia_smi_bin():
    """找 nvidia-smi 可执行文件路径（System32 优先，其次 PATH）。"""
    import shutil as _sh
    cand = [r"C:\Windows\System32\nvidia-smi.exe", _sh.which("nvidia-smi")]
    for p in cand:
        if p and os.path.exists(p):
            return p
    return None


# ---- Intel 核显遥测（IGCL：Intel 显卡驱动自带的 ControlLib.dll）----
# 官方 Control API（ctlPowerTelemetryGet）能读核显：
#   gpuEnergyCounter（能耗，J）/ globalActivityCounter（活动秒数）→ 两次采样差值得
#   功耗(W) 与 利用率(%)；gpuCurrentClockFrequency（MHz）/ gpuVoltage / 风扇；
#   gpuCurrentTemperature 驱动支持才有（Iris Xe 笔记本驱动报 bSupported=False →
#   保持 None 显示「—」，不拿 ACPI 热区冒充核显温度；Arc/新驱动可能支持）。
# ControlLib 缺失/初始化失败 → igcl_devices() 返回 []（该机器退回仅识别核显名）。
_IGCL = {"tried": False, "lib": None, "h": None, "devs": None,
         "prev": {}, "lock": threading.Lock(), "t": 0.0, "rows": [],
         "cls": None}
_IGCL_TTL = 0.9
_ENGINE_DETAIL_OK = False


def _igcl_ensure():
    """惰性加载 ControlLib.dll 并 ctlInit / 枚举 Intel 显卡（失败只试一次）。"""
    if _IGCL["tried"]:
        return _IGCL["lib"] is not None and _IGCL["h"] is not None
    _IGCL["tried"] = True
    try:
        import ctypes as _ct
        from ctypes import (c_uint32, c_uint8, c_uint16, c_int32, c_int64,
                            c_uint64, c_int8, c_int16, c_float, c_double, c_bool,
                            c_void_p, POINTER, byref, sizeof, Structure, Union)
        sd = os.environ.get("SystemRoot", r"C:\Windows")
        pth = os.path.join(sd, "System32", "ControlLib.dll")
        if not os.path.isfile(pth):
            return False
        lib = _ct.WinDLL(pth)

        class _UID(Structure):
            _fields_ = [("Data1", c_uint32), ("Data2", c_uint16),
                        ("Data3", c_uint16), ("Data4", c_uint8 * 8)]

        class _InitArgs(Structure):
            _fields_ = [("Size", c_uint32), ("Version", c_uint8),
                        ("AppVersion", c_uint32), ("flags", c_uint32),
                        ("SupportedVersion", c_uint32), ("ApplicationUID", _UID)]

        class _Val(Union):
            _fields_ = [("data64", c_int64), ("datau64", c_uint64),
                        ("datadouble", c_double)]

        class _Item(Structure):
            _fields_ = [("bSupported", c_bool), ("units", c_int32),
                        ("type", c_int32), ("value", _Val)]

        class _Psu(Structure):
            _fields_ = [("bSupported", c_bool), ("psuType", c_int32),
                        ("energyCounter", _Item), ("voltage", _Item)]

        _A = ("timeStamp", "gpuEnergyCounter", "gpuVoltage",
              "gpuCurrentClockFrequency", "gpuCurrentTemperature",
              "globalActivityCounter", "renderComputeActivityCounter",
              "mediaActivityCounter")
        _B = ("vramEnergyCounter", "vramVoltage", "vramCurrentClockFrequency",
              "vramCurrentEffectiveFrequency", "vramReadBandwidthCounter",
              "vramWriteBandwidthCounter", "vramCurrentTemperature")
        _C = ("gpuVrTemp", "vramVrTemp", "saVrTemp", "gpuEffectiveClock",
              "gpuOverVoltagePercent", "gpuPowerPercent",
              "gpuTemperaturePercent", "vramReadBandwidth", "vramWriteBandwidth")

        class _PT(Structure):
            _fields_ = ([("Size", c_uint32), ("Version", c_uint8)]
                        + [(n, _Item) for n in _A]
                        + [("gpuPowerLimited", c_bool),
                           ("gpuTemperatureLimited", c_bool),
                           ("gpuCurrentLimited", c_bool),
                           ("gpuVoltageLimited", c_bool),
                           ("gpuUtilizationLimited", c_bool)]
                        + [(n, _Item) for n in _B]
                        + [("vramPowerLimited", c_bool),
                           ("vramTemperatureLimited", c_bool),
                           ("vramCurrentLimited", c_bool),
                           ("vramVoltageLimited", c_bool),
                           ("vramUtilizationLimited", c_bool),
                           ("totalCardEnergyCounter", _Item)]
                        + [("psu", _Psu * 5), ("fanSpeed", _Item * 5)]
                        + [(n, _Item) for n in _C])

        lib.ctlInit.argtypes = [POINTER(_InitArgs), POINTER(c_void_p)]
        lib.ctlInit.restype = c_int32
        lib.ctlEnumerateDevices.argtypes = [c_void_p, POINTER(c_uint32),
                                            POINTER(c_void_p)]
        lib.ctlEnumerateDevices.restype = c_int32
        lib.ctlPowerTelemetryGet.argtypes = [c_void_p, POINTER(_PT)]
        lib.ctlPowerTelemetryGet.restype = c_int32
        lib.ctlClose.argtypes = [c_void_p]
        lib.ctlClose.restype = c_int32

        h = c_void_p()
        ok = False
        for flags in (3, 1):
            ia = _InitArgs()
            ia.Size = sizeof(_InitArgs)
            ia.Version = 0
            ia.AppVersion = 0x10001
            ia.flags = flags
            if lib.ctlInit(byref(ia), byref(h)) == 0 and h.value:
                ok = True
                break
        if not ok:
            return False
        n = c_uint32(0)
        if lib.ctlEnumerateDevices(h, byref(n), None) != 0 or n.value <= 0:
            try:
                lib.ctlClose(h)
            except Exception:
                pass
            return False
        arr = (c_void_p * n.value)()
        if lib.ctlEnumerateDevices(h, byref(n), arr) != 0:
            try:
                lib.ctlClose(h)
            except Exception:
                pass
            return False
        devs = []
        for hd in arr:
            if not hd:
                continue
            try:
                # ctlGetDeviceProperties 要拿 LUID：只声明到 name 就够，按官方头文件布局
                class _DevProps(Structure):
                    _fields_ = [
                        ("Size", c_uint32), ("Version", c_uint8),
                        ("pDeviceID", c_void_p), ("device_id_size", c_uint32),
                        ("device_type", c_uint32),
                        ("supported_subfunction_flags", c_uint32),
                        ("driver_version", c_uint64),
                        ("fw_major", c_uint64), ("fw_minor", c_uint64),
                        ("fw_build", c_uint64),
                        ("pci_vendor_id", c_uint32), ("pci_device_id", c_uint32),
                        ("rev_id", c_uint32),
                        ("num_eus_per_sub_slice", c_uint32),
                        ("num_sub_slices_per_slice", c_uint32),
                        ("num_slices", c_uint32),
                        ("name", _ct.c_char * 100),
                        ("graphics_adapter_properties", c_uint32),
                        ("Frequency", c_uint32), ("pci_subsys_id", c_uint16),
                        ("pci_subsys_vendor_id", c_uint16),
                        ("bus", c_uint8), ("device", c_uint8), ("func", c_uint8),
                        ("num_xe_cores", c_uint32), ("reserved", c_uint8 * 108)]
                lib.ctlGetDeviceProperties.argtypes = [c_void_p, POINTER(_DevProps)]
                lib.ctlGetDeviceProperties.restype = c_int32
                buf = c_uint64(0)
                pr = _DevProps()
                pr.Size = sizeof(_DevProps)
                pr.Version = 2
                pr.pDeviceID = _ct.cast(byref(buf), c_void_p)
                pr.device_id_size = 8
                if lib.ctlGetDeviceProperties(hd, byref(pr)) != 0:
                    continue
                if pr.device_type != 1:           # 1 = Graphics
                    continue
                nm = pr.name.decode("utf-8", "replace").strip()
                devs.append({"index": len(devs), "handle": hd,
                             "name": nm or "Intel GPU", "luid": int(buf.value)})
            except Exception:
                continue
        if not devs:
            try:
                lib.ctlClose(h)
            except Exception:
                pass
            return False
        _IGCL.update(lib=lib, h=h, devs=devs,
                     cls={"PT": _PT, "byref": byref, "sizeof": sizeof})
        return True
    except Exception:
        return False


def igcl_devices():
    """Intel 核显列表：[{index, name, luid}]；无 ControlLib / 无核显 → []。"""
    with _IGCL["lock"]:
        if not _igcl_ensure():
            return []
        return [{"index": d["index"], "name": d["name"], "luid": d["luid"]}
                for d in (_IGCL["devs"] or [])]


def igcl_telemetry():
    """Intel 核显遥测（IGCL，0.9s 缓存）：
    [{index, name, luid, util, gpu_mhz, temp, power_w, energy_j,
      mem_mhz, fan_pct, volt}]；无核显/不支持 → []。

    功耗 = gpuEnergyCounter 两次采样差 ÷ dt（首次无基线为 None）；
    利用率 = globalActivityCounter 差 ÷ dt × 100；温度仅驱动上报时非 None。
    """
    with _IGCL["lock"]:
        if not _igcl_ensure():
            return []
        now = time.monotonic()
        if _IGCL["rows"] and now - _IGCL["t"] < _IGCL_TTL:
            return [dict(r) for r in _IGCL["rows"]]
        lib = _IGCL["lib"]
        cls = _IGCL["cls"]
        byref, sizeof, PT = cls["byref"], cls["sizeof"], cls["PT"]
        rows = []
        for d in _IGCL["devs"]:
            t = PT()
            t.Size = sizeof(PT)
            t.Version = 1
            if lib.ctlPowerTelemetryGet(d["handle"], byref(t)) != 0:
                continue

            def _v(item):
                return float(item.value.datadouble) if item.bSupported else None

            e = _v(t.gpuEnergyCounter)
            act = _v(t.globalActivityCounter)
            mhz = _v(t.gpuCurrentClockFrequency)
            temp = _v(t.gpuCurrentTemperature)
            volt = _v(t.gpuVoltage)
            memhz = _v(t.vramCurrentClockFrequency)
            fan = None
            try:
                for i in range(5):
                    fs = _v(t.fanSpeed[i])
                    if fs is not None and fs > 0:
                        fan = fs
                        break
            except Exception:
                pass
            prev = _IGCL["prev"].get(d["luid"])
            power = util = None
            if prev is not None:
                dt = now - prev[0]
                if dt >= 0.25:
                    if e is not None and prev[1] is not None and e >= prev[1]:
                        power = max(0.0, (e - prev[1]) / dt)
                    if act is not None and prev[2] is not None and act >= prev[2]:
                        util = max(0.0, min(100.0, (act - prev[2]) / dt * 100.0))
            _IGCL["prev"][d["luid"]] = (now, e, act)
            rows.append({"index": d["index"], "name": d["name"],
                         "luid": d["luid"], "util": util, "gpu_mhz": mhz,
                         "temp": temp, "power_w": power, "energy_j": e,
                         "mem_mhz": memhz, "fan_pct": fan, "volt": volt})
        _IGCL.update(t=now, rows=rows)
        return [dict(r) for r in rows]


# ---- AMD 独显 ADL（atiadlxx.dll；无 A 卡/无库 → []，不报错）----
# ADL 是 AMD 驱动的官方控制库（atiadlxx.dll），能读温度/频率/风扇/电压；
# 没有 AMD 驱动库时（本机/非 A 卡）惰性初始化失败缓存 None，零开销。
_AMD_ADL = {"probe": False, "api": None, "cb": None}
_AMD_ADL_CACHE = {"t": 0.0, "rows": []}
_AMD_ADL_TTL = 1.0
_AMD_ADL_LOCK = threading.Lock()


def _amd_adl_init():
    """惰性加载 atiadlxx.dll + ADL_Main_Control_Create（失败缓存 None）。"""
    if _AMD_ADL["probe"]:
        return _AMD_ADL["api"]
    _AMD_ADL["probe"] = True
    try:
        import ctypes
        adl = ctypes.WinDLL("atiadlxx.dll")
        msvcrt = ctypes.CDLL("msvcrt")
        msvcrt.malloc.argtypes = [ctypes.c_size_t]
        msvcrt.malloc.restype = ctypes.c_void_p
        _CB = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_int)
        _cb = _CB(lambda n: msvcrt.malloc(n))
        _AMD_ADL["cb"] = _cb      # 防 GC：ADL 之后可能还会回调 malloc
        adl.ADL_Main_Control_Create.argtypes = [_CB, ctypes.c_int]
        adl.ADL_Main_Control_Create.restype = ctypes.c_int
        if adl.ADL_Main_Control_Create(_cb, 1) != 0:
            _AMD_ADL["api"] = None
            return None

        class _ADLTemp(ctypes.Structure):
            _fields_ = [("iSize", ctypes.c_int), ("iTemperature", ctypes.c_int)]

        class _ADLFan(ctypes.Structure):
            _fields_ = [("iSize", ctypes.c_int), ("iSpeedType", ctypes.c_int),
                        ("iFanSpeed", ctypes.c_int), ("iFlags", ctypes.c_int)]

        class _ADLPM(ctypes.Structure):
            _fields_ = [("iSize", ctypes.c_int), ("iEngineClock", ctypes.c_int),
                        ("iMemoryClock", ctypes.c_int), ("iVddc", ctypes.c_int),
                        ("iActivityPercent", ctypes.c_int),
                        ("iCurrentPerformanceLevel", ctypes.c_int),
                        ("iCurrentBusSpeed", ctypes.c_int),
                        ("iCurrentBusLanes", ctypes.c_int),
                        ("iMaximumBusLanes", ctypes.c_int),
                        ("iReserved", ctypes.c_int)]

        _fns = (
            ("ADL_Adapter_NumberOfAdapters_Get",
             [ctypes.POINTER(ctypes.c_int)], ctypes.c_int),
            ("ADL_Overdrive5_Temperature_Get",
             [ctypes.c_int, ctypes.c_int, ctypes.POINTER(_ADLTemp)], ctypes.c_int),
            ("ADL_Overdrive5_CurrentActivity_Get",
             [ctypes.c_int, ctypes.POINTER(_ADLPM)], ctypes.c_int),
            ("ADL_Overdrive5_FanSpeed_Get",
             [ctypes.c_int, ctypes.c_int, ctypes.POINTER(_ADLFan)], ctypes.c_int),
        )
        for _name, _args, _ret in _fns:
            _f = getattr(adl, _name, None)
            if _f is not None:
                _f.argtypes = _args
                _f.restype = _ret
        _AMD_ADL["api"] = {"adl": adl, "Temp": _ADLTemp, "Fan": _ADLFan,
                           "PM": _ADLPM}
    except Exception:
        _AMD_ADL["api"] = None
    return _AMD_ADL["api"]


def amd_adl_telemetry():
    """AMD 独显 ADL 读数（尝试）：[{index(ADL), temp, gpu_mhz, fan_pct, vddc}]。

    没有 atiadlxx.dll（非 A 卡机器）→ []；1s 缓存；单项 rc≠0 该字段 None。
    """
    now = time.monotonic()
    with _AMD_ADL_LOCK:
        if now - _AMD_ADL_CACHE["t"] < _AMD_ADL_TTL:
            return [dict(x) for x in _AMD_ADL_CACHE["rows"]]
        rows = []
        api = _amd_adl_init()
        if api is not None:
            import ctypes
            try:
                adl = api["adl"]
                n = ctypes.c_int(0)
                fn_n = getattr(adl, "ADL_Adapter_NumberOfAdapters_Get", None)
                if fn_n is not None and fn_n(ctypes.byref(n)) == 0:
                    for i in range(max(0, int(n.value))):
                        r = {"index": i, "temp": None, "gpu_mhz": None,
                             "fan_pct": None, "vddc": None}
                        try:
                            t = api["Temp"]()
                            t.iSize = ctypes.sizeof(api["Temp"])
                            fn = getattr(adl, "ADL_Overdrive5_Temperature_Get",
                                         None)
                            if fn is not None and fn(i, 0, ctypes.byref(t)) == 0:
                                r["temp"] = round(t.iTemperature / 1000.0, 1)
                        except Exception:
                            pass
                        try:
                            a = api["PM"]()
                            a.iSize = ctypes.sizeof(api["PM"])
                            fn = getattr(adl, "ADL_Overdrive5_CurrentActivity_Get",
                                         None)
                            if fn is not None and fn(i, ctypes.byref(a)) == 0:
                                if a.iEngineClock > 0:
                                    r["gpu_mhz"] = int(round(a.iEngineClock / 100.0))
                                if a.iVddc > 0:
                                    r["vddc"] = round(a.iVddc / 1000.0, 2)
                        except Exception:
                            pass
                        try:
                            f = api["Fan"]()
                            f.iSize = ctypes.sizeof(api["Fan"])
                            fn = getattr(adl, "ADL_Overdrive5_FanSpeed_Get", None)
                            if (fn is not None
                                    and fn(i, 0, ctypes.byref(f)) == 0
                                    and 0 < f.iFanSpeed <= 100):
                                r["fan_pct"] = int(f.iFanSpeed)
                        except Exception:
                            pass
                        rows.append(r)
            except Exception:
                rows = []
        _AMD_ADL_CACHE.update(t=now, rows=rows)
        return [dict(x) for x in rows]


# ---- GPU Adapter Memory（PDH；核显共享内存占用 / NVIDIA 也可用）----
_GPU_MEM = {"t": 0.0, "q": None, "inst": None, "v": {}}
_GPU_MEM_LOCK = threading.Lock()
_GPU_MEM_TTL = 0.9


def gpu_adapter_memory():
    """{luid: {shared, dedicated, committed}}（字节）；实例变化自动重建查询。"""
    now = time.time()
    with _GPU_MEM_LOCK:
        if _GPU_MEM["q"] is not None and now - _GPU_MEM["t"] < _GPU_MEM_TTL:
            return {k: dict(v) for k, v in _GPU_MEM["v"].items()}
        out = {}
        try:
            insts = list(pdh_instances("GPU Adapter Memory") or [])
            if _GPU_MEM["q"] is None or _GPU_MEM.get("inst") != insts:
                if _GPU_MEM["q"] is not None:
                    try:
                        _GPU_MEM["q"].close()
                    except Exception:
                        pass
                paths = []
                for it in insts:
                    b = "\\GPU Adapter Memory(%s)" % it
                    paths += [b + "\\Shared Usage", b + "\\Dedicated Usage",
                              b + "\\Total Committed"]
                q = _PdhQuery(paths)
                _GPU_MEM["q"] = q if q.open() else None
                _GPU_MEM["inst"] = insts
                _GPU_MEM["v"] = {}
                if _GPU_MEM["q"] is None:
                    _GPU_MEM["t"] = now
                    return {}
            q = _GPU_MEM["q"]
            vals = q.collect_and_read() or {}
            for it in insts:
                lu = _gpu_luid_of(it)
                if lu is None:
                    continue
                b = "\\GPU Adapter Memory(%s)" % it
                sh = vals.get(b + "\\Shared Usage")
                de = vals.get(b + "\\Dedicated Usage")
                co = vals.get(b + "\\Total Committed")
                if sh is None and de is None and co is None:
                    continue
                out[lu] = {"shared": max(0.0, sh or 0.0),
                           "dedicated": max(0.0, de or 0.0),
                           "committed": max(0.0, co or 0.0)}
        except Exception:
            out = {}
        _GPU_MEM.update(t=now, v=out)
        return {k: dict(v) for k, v in out.items()}


# ---- NVIDIA 显存 / 功耗（悬浮窗用；独立函数，不动 _nvidia_smi 的既有字段）----
_NV_EXTRA = {"t": 0.0, "v": None}
_NV_EXTRA_TTL = 5.0
_NV_EXTRA_LOCK = threading.Lock()

# 完整 19 字段（末尾 memory.free / utilization.gpu / temperature.gpu 依次追加）；
# 老驱动不认新字段会整条查询失败 → 逐级回退 19→17→16→9→6→5→4（缺的字段为 None）。
_NV_QUERIES = (
    ("memory.used,memory.total,power.draw,power.limit,fan.speed,"
     "clocks.current.graphics,clocks.current.memory,"
     "utilization.encoder,utilization.decoder,"
     "utilization.memory,power.default_limit,power.max_limit,"
     "clocks.max.graphics,pcie.link.gen.current,pcie.link.width.current,"
     "pstate,memory.free,utilization.gpu,temperature.gpu", 19),
    ("memory.used,memory.total,power.draw,power.limit,fan.speed,"
     "clocks.current.graphics,clocks.current.memory,"
     "utilization.encoder,utilization.decoder,"
     "utilization.memory,power.default_limit,power.max_limit,"
     "clocks.max.graphics,pcie.link.gen.current,pcie.link.width.current,"
     "pstate,memory.free", 17),
    ("memory.used,memory.total,power.draw,power.limit,fan.speed,"
     "clocks.current.graphics,clocks.current.memory,"
     "utilization.encoder,utilization.decoder,"
     "utilization.memory,power.default_limit,power.max_limit,"
     "clocks.max.graphics,pcie.link.gen.current,pcie.link.width.current,"
     "pstate", 16),
    ("memory.used,memory.total,power.draw,power.limit,fan.speed,"
     "clocks.current.graphics,clocks.current.memory,"
     "utilization.encoder,utilization.decoder", 9),
    ("memory.used,memory.total,power.draw,power.limit,fan.speed,"
     "clocks.current.graphics", 6),
    ("memory.used,memory.total,power.draw,power.limit,fan.speed", 5),
    ("memory.used,memory.total,power.draw,power.limit", 4),
)


def _nv_num(s):
    s = (s or "").strip()
    if not s or s.upper() in ("[N/A]", "N/A", "[NOT SUPPORTED]"):
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _gpu_nv_rows():
    """所有 NVIDIA GPU 的扩展读数（nvidia-smi 一次查询，多卡返回多行）。

    返回列表（每卡一个 dict；无 N 卡/查询失败为 []），5 秒缓存。
    字段：mem_used_mb, mem_total_mb, mem_free_mb, power_w, power_limit_w,
          power_default_w, power_max_w, fan_pct, gpu_mhz, mem_mhz, max_mhz,
          enc_pct, dec_pct, mem_util_pct, pstate, pcie_gen, pcie_width,
          util_gpu, temp_gpu。
    """
    with _NV_EXTRA_LOCK:
        now = time.time()
        cur = _NV_EXTRA["v"]
        if isinstance(cur, list) and now - _NV_EXTRA["t"] < _NV_EXTRA_TTL:
            return [dict(x) for x in cur]
        p = _nvidia_smi_bin()
        rows = []
        if p:
            for _qf, _n in _NV_QUERIES:
                rc, out = run([p, "--query-gpu=" + _qf,
                               "--format=csv,noheader,nounits"], timeout=8)
                if rc != 0 or not (out or "").strip():
                    continue
                for line in out.strip().splitlines():
                    if not line.strip():
                        continue
                    parts = [x.strip() for x in line.split(",")]
                    vals = [_nv_num(x) for x in parts] + [None] * 19
                    _ps = parts[15].strip() if len(parts) > 15 else ""
                    rows.append({
                        "mem_used_mb": vals[0], "mem_total_mb": vals[1],
                        "power_w": vals[2], "power_limit_w": vals[3],
                        "fan_pct": vals[4] if _n >= 5 else None,
                        "gpu_mhz": vals[5] if _n >= 6 else None,
                        "mem_mhz": vals[6] if _n >= 9 else None,
                        "enc_pct": vals[7] if _n >= 9 else None,
                        "dec_pct": vals[8] if _n >= 9 else None,
                        "mem_util_pct": vals[9] if _n >= 16 else None,
                        "power_default_w": vals[10] if _n >= 16 else None,
                        "power_max_w": vals[11] if _n >= 16 else None,
                        "max_mhz": vals[12] if _n >= 16 else None,
                        "pcie_gen": vals[13] if _n >= 16 else None,
                        "pcie_width": vals[14] if _n >= 16 else None,
                        "pstate": (_ps if re.match(r"^P\d+$", _ps) else None)
                                  if _n >= 16 else None,
                        "mem_free_mb": vals[16] if _n >= 17 else None,
                        "util_gpu": vals[17] if _n >= 19 else None,
                        "temp_gpu": vals[18] if _n >= 19 else None,
                    })
                break
        _NV_EXTRA.update(t=now, v=rows)
        return [dict(x) for x in rows]


def gpu_nv_all():
    """所有 NVIDIA GPU 的扩展读数列表（多卡每卡一项；无 N 卡 []）。"""
    return _gpu_nv_rows()


def gpu_nv_extra(idx=0):
    """第 idx 张 NVIDIA 卡的扩展读数；无卡/越界 → None（不是 0）。

    兼容旧调用：gpu_nv_extra() 取第一张卡，返回 dict 或 None。
    """
    rows = _gpu_nv_rows()
    try:
        idx = int(idx)
    except (TypeError, ValueError):
        idx = 0
    if not rows or idx < 0 or idx >= len(rows):
        return None
    return rows[idx]


def gpu_devices():
    """自动识别显示设备：

    {"nvidia": [{kind, index, name, vendor, short, monitorable, luid, sidx}, ...],
     "intel":  [{... 核显（IGCL 可读）...}],
     "others": [{name, vendor, monitorable: False}],
     "devices": [可监测设备按统一序号 sidx 排列（NVIDIA 先、核显后）]}

    - NVIDIA：nvidia-smi 可读全部指标；
    - Intel 核显：由 IGCL(ControlLib.dll) 识别，可读占用/共享内存/功耗(能耗差值)/
      频率（温度/风扇看驱动是否上报，Iris Xe 笔记本驱动报不支持）；
    - AMD：DX 适配器注册表（名字含 AMD/Radeon，LUID 与 PDH GPU Engine 同源）→
      PDH 读 3D 占用 / 显存已用·总量（qwMemorySize）/ 编解码，温度等尝试 ADL；
    - others：其余无法监测的 DX 适配器名（虚拟显示已过滤）。
    """
    nv = []
    try:
        nv = _nvidia_smi_cached() or []
    except Exception:
        nv = []
    out_nv = []
    for i, g in enumerate(nv):
        try:
            gi = int(g.get("index")) if g.get("index") is not None else i
        except (TypeError, ValueError):
            gi = i
        out_nv.append({"kind": "nvidia", "index": gi,
                       "name": g.get("name") or ("NVIDIA GPU %d" % (gi + 1)),
                       "vendor": "NVIDIA", "short": "显卡", "monitorable": True,
                       "luid": None})
    out_nv.sort(key=lambda x: x["index"])
    out_intel = []
    try:
        for d in igcl_devices():
            out_intel.append({"kind": "intel", "index": d["index"],
                              "name": d["name"] or "Intel GPU",
                              "vendor": "Intel", "short": "核显",
                              "monitorable": True, "luid": d.get("luid")})
    except Exception:
        out_intel = []
    # AMD 独显：DX 适配器注册表里名字含 AMD/Radeon 的条目（LUID 与 PDH GPU Engine
    # 的实例同源）；只接受 PDH GPU Engine 里确实活跃的 LUID（避免注册表里的陈旧条目）。
    out_amd = []
    try:
        dx = _dx_adapters() or {}
        try:
            active = set(int(x) for x in (_gpu_conn.get("luids") or [])
                         if x is not None)
        except Exception:
            active = set()
        seen = set()
        ai = 0
        for _lu, _nm in dx.items():
            low = (_nm or "").strip().lower()
            if not low or "basic render" in low:
                continue
            if "amd" not in low and "radeon" not in low:
                continue
            try:
                li = int(_lu)
            except (TypeError, ValueError):
                continue
            if li in seen:
                continue
            if active and li not in active:
                continue
            seen.add(li)
            out_amd.append({"kind": "amd", "index": ai,
                            "name": _nm.strip(), "vendor": "AMD",
                            "short": "显卡", "monitorable": True, "luid": li})
            ai += 1
    except Exception:
        out_amd = []
    devs = out_nv + out_intel + out_amd
    for i, d in enumerate(devs):
        d["sidx"] = i
    others = []
    try:
        names = {(x["name"] or "").strip().lower() for x in devs}
        for nm in sorted(set((_dx_adapters() or {}).values())):
            low = (nm or "").strip().lower()
            if not low or "basic render" in low or "microsoft basic" in low:
                continue
            if any(low == n or low in n or n in low for n in names if n):
                continue
            if "virtual" in low:
                continue
            vendor = ("AMD" if ("amd" in low or "radeon" in low) else
                      ("Intel" if "intel" in low else ""))
            others.append({"name": nm.strip(), "vendor": vendor,
                           "monitorable": False, "index": None})
    except Exception:
        others = []
    return {"nvidia": out_nv, "intel": out_intel, "amd": out_amd,
            "others": others, "devices": devs}


def gpu_telemetry_all():
    """统一 GPU 遥测列表（顺序/索引 = gpu_devices()['devices'] 的 sidx）。

    每项字段与 old gpu_nv_all 对齐并补统一字段：
    index, kind, name, luid, gpu, gpu_temp, gpu_mhz, gpu_mem_mhz,
    vram_used_mb, vram_total_mb, mem_free_mb, power_w, power_limit_w,
    power_default_w, power_max_w, fan_pct, enc_pct, dec_pct, mem_util_pct,
    pstate, max_mhz, pcie_gen, pcie_width, gpu_volt, gpu_energy_j。

    Intel 核显：利用率/频率/功耗/温度来自 IGCL；显存=共享内存占用（上限按系统
    物理内存一半，与任务管理器「共享 GPU 内存」口径一致）；编码/解码来自 PDH
    GPU Engine 的 videoencode/videodecode 引擎。
    """
    devs = (gpu_devices() or {}).get("devices") or []
    if not devs:
        return []
    try:
        nv_rows = gpu_nv_all() or []
    except Exception:
        nv_rows = []
    try:
        it_rows = igcl_telemetry() or []
    except Exception:
        it_rows = []
    intel = {}
    for r in it_rows:
        if r.get("luid") is not None:
            intel[int(r["luid"])] = r
    try:
        eng = _gpu_engine_utils() or {}
    except Exception:
        eng = {}
    detail = dict(_GPU_ENGINE_DETAIL or {})
    try:
        mem = gpu_adapter_memory() or {}
    except Exception:
        mem = {}
    total_phys = None
    try:
        total_phys = int(mem_status().ullTotalPhys)
    except Exception:
        total_phys = None
    out = []
    nv_i = 0
    for dv in devs:
        row = {"index": dv.get("sidx"), "kind": dv.get("kind"),
               "name": dv.get("name"), "luid": dv.get("luid"),
               "gpu": None, "gpu_temp": None, "gpu_mhz": None,
               "gpu_mem_mhz": None, "vram_used_mb": None, "vram_total_mb": None,
               "mem_free_mb": None, "power_w": None, "power_limit_w": None,
               "power_default_w": None, "power_max_w": None, "fan_pct": None,
               "enc_pct": None, "dec_pct": None, "mem_util_pct": None,
               "pstate": None, "max_mhz": None, "pcie_gen": None,
               "pcie_width": None, "gpu_volt": None, "gpu_energy_j": None}
        if dv.get("kind") == "nvidia":
            i = nv_i
            nv_i += 1
            r = nv_rows[i] if i < len(nv_rows) else {}
            row.update({
                "gpu": r.get("util_gpu"),
                "gpu_temp": r.get("temp_gpu"),
                "gpu_mhz": r.get("gpu_mhz"),
                "gpu_mem_mhz": r.get("mem_mhz"),
                "vram_used_mb": r.get("mem_used_mb"),
                "vram_total_mb": r.get("mem_total_mb"),
                "mem_free_mb": r.get("mem_free_mb"),
                "power_w": r.get("power_w"),
                "power_limit_w": r.get("power_limit_w"),
                "power_default_w": r.get("power_default_w"),
                "power_max_w": r.get("power_max_w"),
                "fan_pct": r.get("fan_pct"),
                "enc_pct": r.get("enc_pct"),
                "dec_pct": r.get("dec_pct"),
                "mem_util_pct": r.get("mem_util_pct"),
                "pstate": r.get("pstate"),
                "max_mhz": r.get("max_mhz"),
                "pcie_gen": r.get("pcie_gen"),
                "pcie_width": r.get("pcie_width"),
            })
        elif dv.get("kind") == "intel":
            lu = dv.get("luid")
            t = intel.get(int(lu)) if lu is not None else {}
            e = eng.get(int(lu)) if lu is not None else None
            m = mem.get(int(lu)) if lu is not None else None
            util = t.get("util")
            if util is None and e is not None:
                util = max(0.0, min(100.0, float(e)))
            used_mb = total_mb = free_mb = None
            if m and total_phys:
                used_b = float(m.get("shared") or 0.0)
                if used_b <= 0.0:
                    used_b = float(m.get("committed") or 0.0)
                lim = float(total_phys) / 2.0
                if lim > 0:
                    used_mb = round(used_b / 1048576.0, 1)
                    total_mb = round(lim / 1048576.0, 1)
                    free_mb = round(max(0.0, total_mb - used_mb), 1)
            dd = detail.get(int(lu)) if lu is not None else None
            enc = dec = None
            if isinstance(dd, dict):
                if dd.get("videoencode") is not None:
                    enc = round(float(dd["videoencode"]), 1)
                if dd.get("videodecode") is not None:
                    dec = round(float(dd["videodecode"]), 1)
            if enc is None and dec is None and _gpu_conn.get("last") is not None:
                # 引擎采样已就绪且该引擎无活跃 → 0%（不是「没采到」）
                enc = dec = 0.0
            row.update({
                "gpu": util, "gpu_temp": t.get("temp"),
                "gpu_mhz": t.get("gpu_mhz"),
                "gpu_mem_mhz": t.get("mem_mhz"),
                "vram_used_mb": used_mb, "vram_total_mb": total_mb,
                "mem_free_mb": free_mb, "power_w": t.get("power_w"),
                "fan_pct": t.get("fan_pct"), "enc_pct": enc, "dec_pct": dec,
                "max_mhz": t.get("max_mhz"), "pstate": None,
                "gpu_volt": t.get("volt"), "gpu_energy_j": t.get("energy_j"),
            })
        else:                      # AMD（PDH 通用：3D 占用 / 显存 / 编解码；温度等尝试 ADL）
            lu = dv.get("luid")
            _lu = int(lu) if lu is not None else None
            e = eng.get(_lu) if _lu is not None else None
            _m = mem.get(_lu) if _lu is not None else None
            _dd = detail.get(_lu) if _lu is not None else None
            util = (max(0.0, min(100.0, float(e))) if e is not None else None)
            enc = dec = None
            if isinstance(_dd, dict):
                if _dd.get("videoencode") is not None:
                    enc = round(float(_dd["videoencode"]), 1)
                if _dd.get("videodecode") is not None:
                    dec = round(float(_dd["videodecode"]), 1)
            if enc is None and dec is None and _gpu_conn.get("last") is not None:
                enc = dec = 0.0
            used_mb = total_mb = free_mb = None
            if _m is not None:
                used_mb = round(max(0.0, float(_m.get("dedicated") or 0.0))
                                / 1048576.0, 1)
                _tb = None
                try:
                    _gv = gpu_vram() or {}
                    _nm = (dv.get("name") or "").strip().lower()
                    for _k, _b in _gv.items():
                        _kl = (_k or "").strip().lower()
                        if _kl and _nm and (_kl in _nm or _nm in _kl) and _b:
                            _tb = float(_b)
                            break
                except Exception:
                    _tb = None
                if _tb:
                    total_mb = round(_tb / 1048576.0, 1)
                    free_mb = round(max(0.0, total_mb - used_mb), 1)
            _ad = None
            try:
                _ai = dv.get("index")
                for _a in (amd_adl_telemetry() or []):
                    if _a.get("index") == _ai:
                        _ad = _a
                        break
            except Exception:
                _ad = None
            row.update({
                "gpu": util, "vram_used_mb": used_mb, "vram_total_mb": total_mb,
                "mem_free_mb": free_mb, "enc_pct": enc, "dec_pct": dec,
            })
            if isinstance(_ad, dict):
                row.update({
                    "gpu_temp": _ad.get("temp"),
                    "gpu_mhz": _ad.get("gpu_mhz"),
                    "fan_pct": _ad.get("fan_pct"),
                    "gpu_volt": _ad.get("vddc"),
                })
        out.append(row)
    return out

# ---- 系统性能快照（PSAPI K32GetPerformanceInfo；无子进程，~0.1ms）----
def sys_perfinfo():
    """一次 K32GetPerformanceInfo：
    {procs, threads, handles, commit_bytes, commit_limit_bytes, cache_bytes,
     avail_bytes, total_bytes, pool_paged_bytes, pool_nonpaged_bytes}；失败 None。

    免驱动能拿到的「系统/内存」细项都来自这里：进程数、线程数、句柄数、
    提交内存（含页面文件）、系统缓存、可用物理内存、分页/非分页池。
    """
    try:
        import ctypes
        from ctypes import wintypes

        class _PI(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("CommitTotal", ctypes.c_size_t),
                ("CommitLimit", ctypes.c_size_t),
                ("CommitPeak", ctypes.c_size_t),
                ("PhysicalTotal", ctypes.c_size_t),
                ("PhysicalAvailable", ctypes.c_size_t),
                ("SystemCache", ctypes.c_size_t),
                ("KernelTotal", ctypes.c_size_t),
                ("KernelPaged", ctypes.c_size_t),
                ("KernelNonpaged", ctypes.c_size_t),
                ("PageSize", ctypes.c_size_t),
                ("HandleCount", ctypes.c_ulong),
                ("ProcessCount", ctypes.c_ulong),
                ("ThreadCount", ctypes.c_ulong),
            ]

        k32 = ctypes.windll.kernel32
        k32.K32GetPerformanceInfo.argtypes = [ctypes.POINTER(_PI), ctypes.c_ulong]
        k32.K32GetPerformanceInfo.restype = wintypes.BOOL
        pi = _PI()
        pi.cb = ctypes.sizeof(_PI)
        if not k32.K32GetPerformanceInfo(ctypes.byref(pi), pi.cb):
            return None
        pg = int(pi.PageSize or 4096)
        return {
            "procs": int(pi.ProcessCount), "threads": int(pi.ThreadCount),
            "handles": int(pi.HandleCount),
            "commit_bytes": int(pi.CommitTotal) * pg,
            "commit_limit_bytes": int(pi.CommitLimit) * pg,
            "cache_bytes": int(pi.SystemCache) * pg,
            "avail_bytes": int(pi.PhysicalAvailable) * pg,
            "total_bytes": int(pi.PhysicalTotal) * pg,
            "pool_paged_bytes": int(pi.KernelPaged) * pg,
            "pool_nonpaged_bytes": int(pi.KernelNonpaged) * pg,
        }
    except Exception:
        return None


def cpu_cores_percent():
    """每逻辑核占用 %（0~100，clamp）。数据与任务管理器同源（PDH
    `% Processor Utility`，睿频时可 >100，UI 一律夹到 100）。读不到返回 None。"""
    try:
        pc = cpu_per_core() or {}
        cores = pc.get("cores") or []
        if not cores:
            return None
        vals = [c.get("util") for c in cores]
        if all(v is None for v in vals):
            return None
        return [max(0, min(100, int(round(v or 0.0)))) for v in vals]
    except Exception:
        return None


# ---- 系统处理器队列长度（PDH \System\Processor Queue Length，无子进程）----
_SYSQ = {"q": None, "t": 0.0, "v": None}
_SYSQ_TTL = 0.8
_SYSQ_LOCK = threading.Lock()


def sys_queue_len():
    """处理器队列长度（等待调度的线程数，> 核心数说明 CPU 排队）。读不到 None。"""
    now = time.time()
    with _SYSQ_LOCK:
        if now - _SYSQ["t"] < _SYSQ_TTL:
            return _SYSQ["v"]
        v = None
        try:
            q = _SYSQ["q"]
            if q is None:
                q = _PdhQuery(["\\System\\Processor Queue Length"])
                if not q.open():
                    q = None
                _SYSQ["q"] = q
            if q is not None:
                vals = q.collect_and_read() or {}
                raw = vals.get("\\System\\Processor Queue Length")
                if raw is not None:
                    v = max(0.0, float(raw))
        except Exception:
            v = None
        _SYSQ.update(t=now, v=v)
        return v


# ---- CPU 内核 / 用户占用拆分（PDH % Privileged Time / % User Time，悬浮窗用）----
# 实测口径：Privileged + User ≈ Processor Time（≈ cpu_percent()），均不含空闲；
# 内核 = % Privileged Time（含中断/DPC），用户 = % User Time。
_CPU_KU = {"q": None, "t": 0.0, "v": None, "warm": False}
_CPU_KU_TTL = 0.8
_CPU_KU_LOCK = threading.Lock()
_CPU_KU_PATHS = ("\\Processor(_Total)\\% Privileged Time",
                 "\\Processor(_Total)\\% User Time")


def cpu_ku_percent():
    """CPU 占用的内核态 / 用户态拆分：`{"kernel": %, "user": %}`；读不到/未就绪 None。

    - 每次 collect 约 0.1ms（PDH `_PdhQuery` 内部有全局 `_PDH_LOCK` 串行）；
      0.8s 缓存，悬浮窗 1s 一拍复用同一次采样。
    - 刚建查询句柄的第一次调用**不返回数**（PDH 速率计数器要两次采样才有差值，
      刚 open 就 collect 会得到假 0.0）→ 返回 None（UI 保持「…」），下一拍才有值。
    - 任一值读不到 → 该键为 None（**不是 0**，UI 显示「—」）；两个都读不到整体 None。
    - 返回值夹到 0~100（个别驱动/虚拟化环境会报 >100 或负值）。
    """
    now = time.time()
    with _CPU_KU_LOCK:
        if now - _CPU_KU["t"] < _CPU_KU_TTL:
            return _CPU_KU["v"]
        v = None
        try:
            q = _CPU_KU["q"]
            if q is None:
                q = _PdhQuery(list(_CPU_KU_PATHS))
                if not q.open():
                    q = None
                else:
                    _CPU_KU["warm"] = False
                _CPU_KU["q"] = q
            if q is not None:
                if not _CPU_KU["warm"]:
                    # 首拍只标记：open() 里已预热一次，够 0.8s 后再 collect 差值才真
                    _CPU_KU["warm"] = True
                    _CPU_KU.update(t=now, v=None)
                    return None
                vals = q.collect_and_read() or {}
                k = vals.get(_CPU_KU_PATHS[0])
                u = vals.get(_CPU_KU_PATHS[1])

                def _clamp(x):
                    if x is None:
                        return None
                    try:
                        return max(0.0, min(100.0, float(x)))
                    except (TypeError, ValueError):
                        return None

                if k is not None or u is not None:
                    v = {"kernel": _clamp(k), "user": _clamp(u)}
        except Exception:
            v = None
        _CPU_KU.update(t=now, v=v)
        return v


# ---- 多路 CPU：插槽识别 / 每插槽统计（单路时走既有全局函数，不增加开销）----
_CPU_SOCKS = {"t": 0.0, "v": None}
_CPU_SOCKS_TTL = 3600.0
_CPU_SOCKS_LOCK = threading.Lock()


def _cpu_pkg_count():
    """物理 CPU 插槽数（GetLogicalProcessorInformationEx RelationProcessorPackage=3）。"""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        fn = k32.GetLogicalProcessorInformationEx
        fn.restype = wt.BOOL
        fn.argtypes = [wt.DWORD, ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
        size = wt.DWORD(0)
        fn(3, None, ctypes.byref(size))
        if size.value <= 0:
            return 1
        buf = ctypes.create_string_buffer(size.value)
        if not fn(3, buf, ctypes.byref(size)):
            return 1
        raw, end, off, n = buf.raw, size.value, 0, 0
        while off + 8 <= end:
            rel, esize = struct.unpack_from("<II", raw, off)
            if esize <= 0:
                break
            if rel == 3:
                n += 1
            off += (esize + 7) & ~7
        return max(1, n)
    except Exception:
        return 1


def cpu_sockets():
    """物理 CPU 插槽列表：[{index, name, cores, logical}]（单路也返回 1 项）。1 小时缓存。"""
    now = time.time()
    with _CPU_SOCKS_LOCK:
        if _CPU_SOCKS["v"] is not None and now - _CPU_SOCKS["t"] < _CPU_SOCKS_TTL:
            return [dict(x) for x in _CPU_SOCKS["v"]]
    out = []
    n = _cpu_pkg_count()
    if n <= 1:
        name = ""
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                name = str(winreg.QueryValueEx(k, "ProcessorNameString")[0] or "").strip()
        except OSError:
            pass
        name = re.sub(r"\s+", " ", name)
        cores = 0
        try:
            topo = cpu_topology() or {}
            cores = len(topo.get("cores") or [])
        except Exception:
            cores = 0
        logical = int(os.cpu_count() or 0)
        out = [{"index": 0, "name": name or "CPU",
                "cores": cores or logical, "logical": logical}]
    else:
        try:
            rc, txt = ps(
                "Get-CimInstance Win32_Processor | ForEach-Object { "
                "([string]$_.Name -replace '\\s+',' ').Trim() + '|' + "
                "[string]$_.NumberOfCores + '|' + "
                "[string]$_.NumberOfLogicalProcessors }", 20)
            if rc == 0:
                for ln in (txt or "").splitlines():
                    ln = ln.strip()
                    if "|" not in ln:
                        continue
                    parts = ln.split("|")
                    if len(parts) < 3:
                        continue
                    try:
                        cores = int(parts[1])
                        logical = int(parts[2])
                    except (TypeError, ValueError):
                        cores, logical = 0, 0
                    out.append({"index": len(out),
                                "name": parts[0].strip() or ("CPU %d" % (len(out) + 1)),
                                "cores": cores, "logical": logical})
        except Exception:
            out = []
        while len(out) < n:
            out.append({"index": len(out), "name": "CPU %d" % (len(out) + 1),
                        "cores": 0, "logical": 0})
        if len(out) > n:
            out = out[:n]
    with _CPU_SOCKS_LOCK:
        _CPU_SOCKS.update(t=now, v=[dict(x) for x in out])
    return out


_CPU_SOCK_ST = {"q": None, "t": 0.0, "v": None, "warm": False}
_CPU_SOCK_ST_TTL = 0.8
_CPU_SOCK_ST_LOCK = threading.Lock()
_CPU_SOCK_VOLT = {"t": 0.0, "v": None}
_CPU_SOCK_VOLT_TTL = 60.0


def _cpu_sock_groups():
    """PDH Processor Information 的按组 _Total 实例编号（每插槽一组时 = 插槽数）。"""
    try:
        gs = []
        for inst in pdh_instances("Processor Information") or []:
            m = re.match(r"^(\d+),_Total$", inst)
            if m:
                gs.append(int(m.group(1)))
        return sorted(set(gs))
    except Exception:
        return []


def _cpu_sock_voltages(n):
    """多路 CPU 每插槽电压（WMI CurrentVoltage，一次 PowerShell，60 秒缓存）。"""
    now = time.time()
    if _CPU_SOCK_VOLT["v"] is not None and now - _CPU_SOCK_VOLT["t"] < _CPU_SOCK_VOLT_TTL:
        return list(_CPU_SOCK_VOLT["v"])
    vals = []
    try:
        rc, out = ps("Get-CimInstance Win32_Processor | ForEach-Object { "
                     "[string]$_.CurrentVoltage }", 20)
        if rc == 0:
            for ln in (out or "").splitlines():
                t = ln.strip()
                if not t:
                    continue
                if t.isdigit() and int(t) > 0:
                    raw = int(t)
                    vals.append(raw / 10.0 if raw < 100 else raw / 1000.0)
                else:
                    vals.append(None)
    except Exception:
        vals = []
    if len(vals) < n:
        vals += [None] * (n - len(vals))
    vals = vals[:n]
    _CPU_SOCK_VOLT.update(t=now, v=list(vals))
    return list(vals)


def cpu_socket_stats():
    """多路 CPU 每插槽实时数据：
    [{index, load, kernel, user, mhz, cores, cores_mhz, volt}]。

    单路 / 读不到 → None（单路走既有全局 cpu_percent 等）。
    每插槽进程组（`Processor Information(N,_Total)`）与插槽数一致时按组读
    load/kernel/user；mhz 与每核占用来自 cpu_per_core() 的 per-core 数据按组归并。
    """
    socks = cpu_sockets()
    if len(socks) <= 1:
        return None
    now = time.time()
    with _CPU_SOCK_ST_LOCK:
        if now - _CPU_SOCK_ST["t"] < _CPU_SOCK_ST_TTL and _CPU_SOCK_ST["v"] is not None:
            return [dict(x) for x in _CPU_SOCK_ST["v"]]
        v = None
        try:
            groups = _cpu_sock_groups()
            if len(groups) == len(socks):
                q = _CPU_SOCK_ST["q"]
                if q is None:
                    paths = []
                    for g in groups:
                        base = "\\Processor Information(%d,_Total)" % g
                        paths += [base + "\\% Processor Time",
                                  base + "\\% Privileged Time",
                                  base + "\\% User Time"]
                    q = _PdhQuery(paths)
                    if q.open():
                        _CPU_SOCK_ST["q"] = q
                        _CPU_SOCK_ST["warm"] = False
                    else:
                        q = None
                if q is not None:
                    if not _CPU_SOCK_ST["warm"]:
                        _CPU_SOCK_ST["warm"] = True
                    else:
                        vals = q.collect_and_read() or {}

                        def _cl(x):
                            if x is None:
                                return None
                            try:
                                return max(0.0, min(100.0, float(x)))
                            except (TypeError, ValueError):
                                return None

                        rows = []
                        ok = True
                        for g in groups:
                            base = "\\Processor Information(%d,_Total)" % g
                            ld = _cl(vals.get(base + "\\% Processor Time"))
                            kn = _cl(vals.get(base + "\\% Privileged Time"))
                            us = _cl(vals.get(base + "\\% User Time"))
                            if ld is None and kn is None and us is None:
                                ok = False
                                break
                            rows.append({"load": ld, "kernel": kn, "user": us,
                                         "mhz": None, "cores": None,
                                         "cores_mhz": None})
                        if ok:
                            per_group = {}
                            try:
                                pc = cpu_per_core() or {}
                                for c in pc.get("cores") or []:
                                    gid = c.get("group")
                                    if gid is not None:
                                        per_group.setdefault(gid, []).append(c)
                            except Exception:
                                per_group = {}
                            volts = _cpu_sock_voltages(len(socks))
                            for i, (g, row) in enumerate(zip(groups, rows)):
                                cs = per_group.get(g) or []
                                if cs:
                                    row["cores"] = [max(0, min(100, int(round(
                                        c.get("util") or 0)))) for c in cs]
                                    row["cores_mhz"] = [
                                        int(round(c.get("mhz")))
                                        if c.get("mhz") else None for c in cs]
                                    ms = [c.get("mhz") for c in cs if c.get("mhz")]
                                    if ms:
                                        row["mhz"] = sum(ms) / float(len(ms))
                                row["volt"] = volts[i] if i < len(volts) else None
                            for i, row in enumerate(rows):
                                row["index"] = socks[i].get("index", i) if i < len(socks) else i
                            v = rows
        except Exception:
            v = None
        _CPU_SOCK_ST.update(t=now, v=v)
        return [dict(x) for x in v] if v is not None else None


# ---- 物理磁盘快速枚举（悬浮窗「磁盘 1/2」选项用；不跑 PowerShell）----
_PHYS_DISKS = {"t": 0.0, "v": None}
_PHYS_DISKS_TTL = 300.0


def _disk_model_from_enum(sv):
    """'SCSI\\Disk&Ven_NVMe&Prod_Fanxiang_S500Pro\\4&...' → 'Fanxiang S500Pro'。"""
    try:
        a = str(sv or "").find("Prod_")
        if a < 0:
            return ""
        seg = str(sv)[a + 5:].split("\\", 1)[0].split("&", 1)[0]
        return seg.replace("_", " ").strip()[:24]
    except Exception:
        return ""


def physical_disks():
    """快速列出物理磁盘（注册表 `disk\\Enum`，免 PowerShell，实测 <1ms）：

    [{"index": 0, "label": "磁盘 1", "model": "WD PC SN740 SDDP"}, ...]
    index = 物理磁盘号（同 disk_smart() 行的 dev / Get-PhysicalDisk DeviceId）。
    读不到注册表 → 兜底 [{index: 0, label: "磁盘 1", model: ""}]（绝不返回空）。
    """
    now = time.time()
    if _PHYS_DISKS["v"] is not None and now - _PHYS_DISKS["t"] < _PHYS_DISKS_TTL:
        return [dict(x) for x in _PHYS_DISKS["v"]]
    out = []
    try:
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                           r"SYSTEM\CurrentControlSet\Services\disk\Enum")
        cnt = 0
        items = {}
        try:
            nvals = winreg.QueryInfoKey(k)[1]
            for i in range(nvals):
                nm, val, _t = winreg.EnumValue(k, i)
                if str(nm).lower() == "count":
                    try:
                        cnt = int(val)
                    except (TypeError, ValueError):
                        pass
                elif str(nm).isdigit() and isinstance(val, str):
                    items[int(nm)] = _disk_model_from_enum(val)
        finally:
            winreg.CloseKey(k)
        if not items and cnt > 0:
            items = {i: "" for i in range(cnt)}
        for idx in sorted(items)[:8]:
            out.append({"index": int(idx), "label": "磁盘 %d" % (int(idx) + 1),
                        "model": items.get(idx) or ""})
    except Exception:
        out = []
    if not out:
        out = [{"index": 0, "label": "磁盘 1", "model": ""}]
    _PHYS_DISKS.update(t=now, v=out)
    return [dict(x) for x in out]


# ---- 内存频率（悬浮窗用；WMI ConfiguredClockSpeed，10 分钟缓存）----
_MEM_FREQ = {"t": 0.0, "v": None}
_MEM_FREQ_TTL = 600.0


def mem_freq_mhz():
    """内存配置频率（MHz，多条取最大）。读不到返回 None（不是 0）。

    10 分钟缓存：频率不随运行变化，WMI 查询要起 PowerShell（~1.5s）。
    """
    now = time.time()
    if _MEM_FREQ["t"] > 0 and now - _MEM_FREQ["t"] < _MEM_FREQ_TTL:
        return _MEM_FREQ["v"]
    v = None
    try:
        rc, out = ps("(Get-CimInstance Win32_PhysicalMemory | "
                     "Measure-Object -Property ConfiguredClockSpeed -Maximum).Maximum", 20)
        if rc == 0:
            for _ln in (out or "").splitlines():
                _s = _ln.strip()
                if _s.isdigit() and int(_s) > 0:
                    v = int(_s)
                    break
    except Exception:
        v = None
    _MEM_FREQ.update(t=now, v=v)
    return v


# ---- CPU 电压（悬浮窗用；WMI CurrentVoltage，30 秒缓存）----
_CPU_VOLT = {"t": 0.0, "v": None}
_CPU_VOLT_TTL = 30.0


def cpu_voltage():
    """CPU 电压（V）。WMI `Win32_Processor.CurrentVoltage` 是 0.1V 步进值
    （本机读到 11 → 1.10V；有的机器直接给 mV）；不支持/读 0 → 返回 None。

    30 秒缓存：WMI 查询要起 PowerShell（~1.5s），电压变化慢，不值得每秒拉。
    """
    now = time.time()
    if _CPU_VOLT["t"] > 0 and now - _CPU_VOLT["t"] < _CPU_VOLT_TTL:
        return _CPU_VOLT["v"]
    v = None
    try:
        rc, out = ps("Get-CimInstance Win32_Processor | "
                     "Select-Object -First 1 -ExpandProperty CurrentVoltage", 20)
        if rc == 0:
            for _ln in (out or "").splitlines():
                _s = _ln.strip()
                if _s.isdigit():
                    raw = int(_s)
                    if raw > 0:
                        v = raw / 10.0 if raw < 100 else raw / 1000.0
                    break
    except Exception:
        v = None
    _CPU_VOLT.update(t=now, v=v)
    return v


# ---- CPU 当前主频（任务管理器同款口径：标称基础频率 × % Processor Performance）----
_CPU_BASE = {"mhz": None}
_CPU_FREQ = {"q": None, "t": 0.0, "mhz": None}
_CPU_FREQ_TTL = 1.0


def _cpu_base_mhz():
    """注册表里的标称基础频率（静态，读一次缓存）。"""
    if _CPU_BASE["mhz"] is not None:
        return _CPU_BASE["mhz"]
    val = None
    try:
        with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            mhz, _t = winreg.QueryValueEx(k, "~MHz")
            val = int(mhz) or None
    except Exception:
        val = None
    _CPU_BASE["mhz"] = val
    return val


def cpu_freq_mhz():
    """当前主频（MHz）。读不到返回 None。

    `% Processor Performance` 是相对标称频率的百分比（睿频时 >100），
    与任务管理器「速度」列同口径。PDH 首样本无效 → 首次调用多半返回 None，
    1 秒后正常（UI 显示「—」再变数字，不用报错）。
    """
    now = time.time()
    if _CPU_FREQ["t"] > 0 and now - _CPU_FREQ["t"] < _CPU_FREQ_TTL:
        return _CPU_FREQ["mhz"]
    base = _cpu_base_mhz()
    if not base:
        return None
    if _CPU_FREQ["q"] is None:
        q = _PdhQuery(["\\Processor Information(_Total)\\% Processor Performance"])
        if not q.open():
            _CPU_FREQ.update(t=now, mhz=None)
            return None
        _CPU_FREQ["q"] = q
    mhz = None
    try:
        vals = _CPU_FREQ["q"].collect_and_read() or {}
        pct = vals.get("\\Processor Information(_Total)\\% Processor Performance")
        if pct is not None:
            mhz = int(round(base * pct / 100.0))
    except Exception:
        mhz = None
    _CPU_FREQ.update(t=now, mhz=mhz)
    return mhz


def gpu_clk_lock_get():
    """读当前/最大核心频率（NVIDIA，nvidia-smi）。非 N 卡或无 nvidia-smi 返回 ok=False。"""
    p = _nvidia_smi_bin()
    if p is None:
        return {"ok": False, "cur": None, "max": None,
                "label": "未找到 NVIDIA 显卡 / nvidia-smi"}
    rc, out = run([p, "--query-gpu=clocks.sm,clocks.max.sm",
                   "--format=csv,noheader,nounits"], timeout=15)
    if rc != 0 or not out.strip():
        return {"ok": False, "cur": None, "max": None,
                "label": "查询频率失败（可能未管理员）"}
    parts = out.strip().splitlines()[0].split(",")
    try:
        cur = int(parts[0].strip()) if parts[0].strip() else None
        mx = int(parts[1].strip()) if parts[1].strip() else None
    except (ValueError, IndexError):
        return {"ok": False, "cur": None, "max": None, "label": "频率解析失败"}
    return {"ok": True, "cur": cur, "max": mx,
            "label": ("当前 %d MHz / 最大 %d MHz" % (cur, mx))
            if (cur is not None and mx is not None) else "读取到频率"}


def gpu_clk_lock_set(mhz):
    """锁定核心频率到指定 MHz（nvidia-smi -lgc mhz,mhz）。需管理员，临时生效（重启失效）。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（锁频要管理员）"}
    try:
        mhz = int(mhz)
    except (TypeError, ValueError):
        return {"ok": False, "msg": "频率值非法：%s" % mhz}
    if mhz < 300 or mhz > 3000:
        return {"ok": False, "msg": "频率需在 300-3000 MHz 之间"}
    p = _nvidia_smi_bin()
    if p is None:
        return {"ok": False, "msg": "未找到 NVIDIA 显卡 / nvidia-smi"}
    rc, out = run([p, "-lgc", "%d,%d" % (mhz, mhz)], timeout=20)
    if rc != 0:
        return {"ok": False, "msg": "锁频失败：%s"
                % ((out or "").strip()[:160] or "无输出（可能该卡不支持锁频）")}
    after = gpu_clk_lock_get()
    # -lgc 锁定的是频率上限，复核应看 clocks.max.sm（after["max"]），不能用
    # clocks.sm（after["cur"] 实时频率）——满载触发功耗/温度墙时实时频率会低于
    # 锁定值，用 cur 会在用户最需要锁频的高负载场景误报「锁频失败」。
    if after.get("ok") and after.get("max") is not None and abs(after["max"] - mhz) > 50:
        return {"ok": False, "msg": "回读复核：期望锁 %d 实际上限 %d" % (mhz, after["max"])}
    return {"ok": True, "cur": after.get("cur"),
            "msg": "已锁定核心频率 %d MHz（重启后自动恢复默认）" % mhz}


def gpu_clk_lock_reset():
    """恢复默认频率（nvidia-smi -rgc）。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限"}
    p = _nvidia_smi_bin()
    if p is None:
        return {"ok": False, "msg": "未找到 NVIDIA 显卡 / nvidia-smi"}
    rc, out = run([p, "-rgc"], timeout=20)
    if rc != 0:
        return {"ok": False, "msg": "恢复失败：%s" % ((out or "").strip()[:160] or "无输出")}
    return {"ok": True, "msg": "已恢复默认频率（解除锁定）"}


def _gpu_power_parse(out):
    """解析 `--query-gpu=power.limit,power.default_limit,power.min_limit,power.max_limit`
    的首行 CSV，返回 (cur, default, mn, mx) 四个 float 或 None。"""
    line = (out or "").strip().splitlines()
    if not line:
        return None, None, None, None
    parts = line[0].split(",")

    def _f(s):
        try:
            s = (s or "").strip()
            return float(s) if s else None
        except ValueError:
            return None
    cur = _f(parts[0]) if len(parts) > 0 else None
    default = _f(parts[1]) if len(parts) > 1 else None
    mn = _f(parts[2]) if len(parts) > 2 else None
    mx = _f(parts[3]) if len(parts) > 3 else None
    return cur, default, mn, mx


def gpu_power_limit_get():
    """读当前 / 默认 / 可设范围的功耗上限（NVIDIA，nvidia-smi）。非 N 卡返回 ok=False。"""
    p = _nvidia_smi_bin()
    if p is None:
        return {"ok": False, "cur": None, "default": None, "min": None, "max": None,
                "label": "未找到 NVIDIA 显卡 / nvidia-smi"}
    rc, out = run([p, "--query-gpu=power.limit,power.default_limit,"
                   "power.min_limit,power.max_limit",
                   "--format=csv,noheader,nounits"], timeout=15)
    if rc != 0 or not (out or "").strip():
        return {"ok": False, "cur": None, "default": None, "min": None, "max": None,
                "label": "查询功耗上限失败（可能未管理员或不支持）"}
    cur, default, mn, mx = _gpu_power_parse(out)
    if cur is None:
        return {"ok": False, "cur": None, "default": default, "min": mn, "max": mx,
                "label": "读不到功耗上限（驱动未回报）"}
    label = "当前功耗上限 %g W（默认 %g W）" % (cur, default if default else cur)
    return {"ok": True, "cur": cur, "default": default, "min": mn, "max": mx,
            "label": label}


def gpu_power_limit_set(w):
    """设置功耗上限到指定瓦（nvidia-smi -pl）。需管理员，临时生效（重启恢复默认）。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（调功耗墙要管理员）"}
    try:
        w = float(w)
    except (TypeError, ValueError):
        return {"ok": False, "msg": "功耗值非法：%s" % w}
    if w < 30 or w > 1000:
        return {"ok": False, "msg": "功耗需在 30-1000 W 之间"}
    p = _nvidia_smi_bin()
    if p is None:
        return {"ok": False, "msg": "未找到 NVIDIA 显卡 / nvidia-smi"}
    # 先读范围，越界时给明确提示（部分卡 -pl 直接拒绝，错误信息含糊）
    before = gpu_power_limit_get()
    if before.get("ok"):
        mn, mx = before.get("min"), before.get("max")
        if mn is not None and w < mn - 0.5:
            return {"ok": False, "msg": "功耗下限 %g W，不能设更低" % mn}
        if mx is not None and w > mx + 0.5:
            return {"ok": False, "msg": "功耗上限 %g W，不能设更高（超出硬件范围）" % mx}
    rc, out = run([p, "-pl", "%g" % w], timeout=20)
    if rc != 0:
        return {"ok": False, "msg": "设置功耗墙失败：%s"
                % ((out or "").strip()[:160] or "无输出（该卡可能不支持调功耗墙）")}
    # 回读复核：-pl 会四舍五入到整数瓦，容差 ±2 W
    after = gpu_power_limit_get()
    if after.get("ok") and after.get("cur") is not None and abs(after["cur"] - w) > 2:
        return {"ok": False, "msg": "回读复核：期望 %g W 实际 %g W" % (w, after["cur"])}
    return {"ok": True, "cur": after.get("cur"),
            "msg": "已设功耗上限 %g W（重启后恢复默认）" % w}


def gpu_power_limit_reset():
    """恢复默认功耗上限（nvidia-smi -pl <default>）。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限"}
    p = _nvidia_smi_bin()
    if p is None:
        return {"ok": False, "msg": "未找到 NVIDIA 显卡 / nvidia-smi"}
    cur = gpu_power_limit_get()
    default = cur.get("default") if cur.get("ok") else None
    if not default:
        return {"ok": False, "msg": "读不到默认功耗上限，无法恢复（可手动重设）"}
    return gpu_power_limit_set(default)


# 全显卡（多 GPU）：PDH「GPU Engine」计数器（所有厂商通用，任务管理器同款）
# + HKLM\SOFTWARE\Microsoft\DirectX 的 AdapterLuid -> 显卡名 映射
def _dx_adapters():
    """返回 {AdapterLuid(int): 显卡名}。DirectX 子键每个适配器一条，含 AdapterLuid。"""
    import winreg
    out = {}
    try:
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\DirectX")
    except OSError:
        return out
    i = 0
    while True:
        try:
            sub = winreg.EnumKey(k, i)
        except OSError:
            break
        i += 1
        try:
            sk = winreg.OpenKey(k, sub)
            try:
                name = winreg.QueryValueEx(sk, "Description")[0]
                luid = int(winreg.QueryValueEx(sk, "AdapterLuid")[0])
                out[luid] = name
            except OSError:
                pass
            finally:
                winreg.CloseKey(sk)
        except OSError:
            continue
    winreg.CloseKey(k)
    return out


def _gpu_luid_of(inst_name):
    """'pid_1_luid_0x00000000_0x00013819_phys_0_...' -> int64 LUID。"""
    m = re.search(r"luid_0x([0-9A-Fa-f]{8})_0x([0-9A-Fa-f]{8})", inst_name)
    if not m:
        return None
    return (int(m.group(1), 16) << 32) | int(m.group(2), 16)






def _gpu_pid_of(inst):
    """从 GPU Engine 实例名取进程号：'pid_1234_luid_0x...' -> 1234。"""
    m = re.search(r"pid_(\d+)", inst or "")
    return int(m.group(1)) if m else None


_GPU_ENGINE_DETAIL = {}
# 遥测明细需要的引擎类型（3D + 视频编解码）；占用/进程聚合仍只按 3D（口径不变）
_GPU_ENGINE_QUERY_TYPES = tuple(_GPU_ENGINE_TYPES) + (
    "engtype_VideoDecode", "engtype_VideoEncode")


def _gpu_engine_utils():
    """1s 采样：返回 {luid_int: 占用%}，同时把 {pid: 占用%} 写入 _GPU_BY_PID，
    每 LUID 每引擎类型（3d/videodecode/videoencode/copy…）明细写入 _GPU_ENGINE_DETAIL。
    会因 PDH 速率计数器没有新基线得到全 0，覆盖掉 _GPU_BY_PID。"""
    if _pdh is None:
        return {}
    now = time.time()
    with _gpu_conn_lock:
        if _gpu_conn["q"] is not None and now - _gpu_conn["lt"] < 0.9:
            return _gpu_conn["last"] or {}
        if now - _gpu_conn["t"] > _GPU_CONN_TTL or _gpu_conn["q"] is None:
            if _gpu_conn["q"]:
                _gpu_conn["q"].close()
                _gpu_conn["q"] = None
            insts = [i for i in pdh_instances("GPU Engine")
                     if any(t in i for t in _GPU_ENGINE_QUERY_TYPES)][:400]
            q = _PdhQuery(["\\GPU Engine(%s)\\Utilization Percentage" % i
                           for i in insts])
            luids = sorted({l for l in (_gpu_luid_of(i) for i in insts)
                            if l is not None})
            if q.open():
                _gpu_conn.update(t=now, q=q, luids=luids)
            else:
                _gpu_conn.update(t=now, q=None, luids=[])
                return {}
            _gpu_conn.update(lt=now, last=None)
            return {}          # 首个样本只做基线
        vals = _gpu_conn["q"].collect_and_read()
        _gpu_conn["lt"] = now
    agg = {}
    by_pid = {}
    detail = {}
    for p, v in vals.items():
        if v:
            fv = float(v)
            lu = _gpu_luid_of(p)
            is_3d = "engtype_3D" in p       # 占用 / 进程口径只看 3D（同旧行为）
            if lu is not None:
                if is_3d:
                    agg[lu] = min(100.0, agg.get(lu, 0.0) + fv)
                if "engtype_" in p:
                    # 实例名形如 "..._engtype_VideoDecode)\Utilization Percentage"：
                    # 在 ')' 处截断，否则 key 会是 "3d)\utilization percentage"
                    typ = p.rsplit("engtype_", 1)[-1].split(")", 1)[0].strip().lower()
                    if typ:
                        d = detail.setdefault(lu, {})
                        d[typ] = min(100.0, d.get(typ, 0.0) + fv)
            if is_3d:
                pid = _gpu_pid_of(p)
                if pid is not None:
                    by_pid[pid] = min(100.0, by_pid.get(pid, 0.0) + fv)
    _gpu_conn["last"] = agg
    _GPU_BY_PID.clear()
    _GPU_BY_PID.update(by_pid)
    _GPU_ENGINE_DETAIL.clear()
    _GPU_ENGINE_DETAIL.update(detail)
    return agg


def _gpu_base():
    """8s：全显卡名单。{index, name, luid, temp, nv_util}（nv_util/temp 是 NVIDIA 兜底值）。"""
    nv = _nvidia_smi_cached()
    adapters = _dx_adapters()
    out = []
    for lu in _gpu_conn["luids"] or []:
        name = adapters.get(lu)
        if not name or "Microsoft Basic Render" in name:   # WARP 软渲染不是真显卡
            continue
        e = {"name": name, "luid": lu, "temp": None, "nv_util": None,
             "clk": None, "mem_clk": None}
        for g in nv:
            if g["name"].strip().lower() in name.strip().lower():
                e["temp"] = g.get("temp")
                e["nv_util"] = g.get("util")
                e["clk"] = g.get("clk")
                e["mem_clk"] = g.get("mem_clk")
        out.append(e)
    # nvidia-smi 有、但引擎实例没出现的（驱动刚加载等），兜底补上
    for g in nv:
        if not any(g["name"].strip().lower() in e["name"].lower() for e in out):
            out.append({"name": g["name"], "luid": None, "temp": g.get("temp"),
                        "nv_util": g.get("util"),
                        "clk": g.get("clk"), "mem_clk": g.get("mem_clk")})
    if not out:
        agg = _gpu_aggregate_cached()
        if agg is not None:
            out = [{"name": "GPU（聚合）", "luid": None, "temp": None,
                    "nv_util": int(round(agg))}]
    for i, e in enumerate(out):
        e["index"] = i
    return out


# CPU 调试：大小核拓扑 / 电源计划 / 处理器状态 / EPP / 进程亲和
def cpu_topology():
    """用 GetLogicalProcessorInformationEx 拿每个物理核的 EfficiencyClass。
    """
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    GLPIE = k32.GetLogicalProcessorInformationEx
    GLPIE.restype = wt.BOOL
    GLPIE.argtypes = [wt.DWORD, ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]

    RelationProcessorCore = 0
    size = wt.DWORD(0)
    GLPIE(RelationProcessorCore, None, ctypes.byref(size))
    buf = ctypes.create_string_buffer(size.value)
    if not GLPIE(RelationProcessorCore, buf, ctypes.byref(size)):
        return None
    # SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX (x64):
    #   +24 GROUP_AFFINITY { Mask(ULONG_PTR), Group(WORD) }
    MASK = (1 << ctypes.sizeof(ctypes.c_void_p) * 8) - 1
    off = 0
    raw = buf.raw
    end = size.value
    cores = []
    logical_index = 0
    while off + 8 <= end:
        rel, esize = struct.unpack_from("<II", raw, off)
        if esize <= 0:
            break
        if rel == 0:  # ProcessorCore
            eff = raw[off + 8 + 1]
            mask = int.from_bytes(raw[off + 8 + 24: off + 8 + 24 + ctypes.sizeof(ctypes.c_void_p)],
                                  "little")
            logicals = []
            m = mask
            bit = 0
            while m:
                if m & 1:
                    logicals.append(bit)
                m >>= 1
                bit += 1
            # 掩码位是全局逻辑处理器编号（单组系统）
            cores.append({"efficiency": eff, "mask": mask, "logicals": logicals})
            logical_index += len(logicals)
        off += (esize + 7) & ~7  # 8 字节对齐
    p_logicals, e_logicals = [], []
    for c in cores:
        (p_logicals if c["efficiency"] > 0 else e_logicals).extend(c["logicals"])
    name, mhz = "", 0
    try:
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                           r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
        name = winreg.QueryValueEx(k, "ProcessorNameString")[0]
        mhz = int(winreg.QueryValueEx(k, "~MHz")[0])
        winreg.CloseKey(k)
    except OSError:
        pass
    all_l = sorted(l for c in cores for l in c["logicals"])
    return {"logical": len(all_l), "cores": cores,
            "p_logicals": p_logicals, "e_logicals": e_logicals,
            "p_cores": len([c for c in cores if c["efficiency"] > 0]),
            "e_cores": len([c for c in cores if c["efficiency"] == 0]),
            "base_mhz": mhz, "name": name}


def cpu_ccds():
    """用 GetLogicalProcessorInformationEx(RelationCache) 拿 L3 缓存分组（≈ CCD）。

    AMD Ryzen 每个 CCD 有一个 L3 cache，所以 L3 分组近似 CCD。返回
    ``[{id, mask, logicals}]``；单 CCD 或读不到返回空列表（无跨 CCD 问题）。
    """
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    GLPIE = k32.GetLogicalProcessorInformationEx
    GLPIE.restype = wt.BOOL
    GLPIE.argtypes = [wt.DWORD, ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
    RelationCache = 2
    size = wt.DWORD(0)
    GLPIE(RelationCache, None, ctypes.byref(size))
    if size.value == 0:
        return []
    buf = ctypes.create_string_buffer(size.value)
    if not GLPIE(RelationCache, buf, ctypes.byref(size)):
        return []
    raw = buf.raw
    end = size.value
    off = 0
    ptr_size = ctypes.sizeof(ctypes.c_void_p)
    ccds = []
    while off + 8 <= end:
        rel, esize = struct.unpack_from("<II", raw, off)
        if esize <= 0:
            break
        if rel == RelationCache:
            level = raw[off + 8]                          # CACHE_RELATIONSHIP.Level
            ctype = struct.unpack_from("<I", raw, off + 8 + 8)[0]  # .Type
            if level == 3 and ctype == 2:                  # L3 + CacheUnified
                mask = int.from_bytes(
                    raw[off + 8 + 32: off + 8 + 32 + ptr_size], "little")
                logicals = []
                m = mask
                bit = 0
                while m:
                    if m & 1:
                        logicals.append(bit)
                    m >>= 1
                    bit += 1
                if logicals:
                    ccds.append({"id": len(ccds), "mask": mask,
                                 "logicals": logicals})
        off += (esize + 7) & ~7
    return ccds


def cpu_plans():
    """powercfg /list -> [{'guid','name','active'}]，并附当前活跃计划。
    """
    rc, out = run(["powercfg", "/list"], timeout=30)
    act = _active_scheme().lower()
    plans = []
    for line in (out or "").splitlines():
        m = re.search(r"([0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})\s+(?:\((.+?)\))?", line)
        if not m:
            continue
        guid = m.group(1)
        plans.append({"guid": guid, "name": (m.group(2) or "").strip(),
                      "active": (guid.lower() == act) if act else ("*" in line)})
    return plans

































def _active_scheme():
    """当前生效的电源计划 GUID（读注册表，比再起一个 powercfg 进程便宜得多）。"""
    if winreg is None:
        return ""
    try:
        with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes") as k:
            return str(winreg.QueryValueEx(k, "ActivePowerScheme")[0] or "")
    except OSError:
        return ""


def power_active_snapshot():
    """当前生效的电源计划 {guid, name, error}（**纯只读**）。
    """
    g = (_active_scheme() or "").lower()
    if not g:
        return {"guid": "", "name": "", "error": "读不到当前生效的电源计划"}
    name = ""
    if winreg is not None:
        try:
            with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes"
                    "\\" + g) as k:
                name = str(winreg.QueryValueEx(k, "FriendlyName")[0] or "")
        except OSError:
            pass
    return {"guid": g, "name": name.strip(), "error": ""}


def _parse_q_processor(scheme="SCHEME_CURRENT"):
    """powercfg -q <scheme> SUB_PROCESSOR -> {设置GUID: AC值}"""
    rc, out = run(["powercfg", "-q", scheme, _PROC_SUB], timeout=60)
    vals = {}
    cur = None
    for line in (out or "").splitlines():
        line = line.strip()
        m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", line)
        if "电源设置 GUID" in line or "Power Setting GUID" in line or m:
            if m:
                cur = m.group(1)
            continue
        m2 = re.search(r"(?:当前交流电源设置索引|Current AC Power Setting Index)\s*:\s*(0x[0-9a-fA-F]+)", line)
        if m2 and cur:
            vals[cur] = int(m2.group(1), 16)
    return vals






def cpu_proc_states(guid=None):
    """读取指定电源计划的处理器参数（不传则读当前生效计划）。

    ⚠️ **纯读，绝不改用户的电源计划**。
    这里原来会先跑一次
    `powercfg -attributes SUB_PROCESSOR <EPP> -ATTRIB_HIDE`
    把 EPP 设置从「隐藏」改成「显示」，好让 `powercfg -q` 能读出它。
    但 `-attributes` 是**写进当前生效计划**的 —— 等于用户一进「电源管理」页，
    他的电源计划就被我们改了（用户就是这么发现的）。
    而且本机实测那个计划里 **EPP 根本没设过**（SUB_PROCESSOR 下只有 3 个设置），
    解除隐藏纯属副作用、白改。
    现在读不到就如实返回 None，界面显示「未设置（默认）」——
    **读操作不该有任何写副作用。**
    """
    scheme = guid if _is_guid(guid) else "SCHEME_CURRENT"
    vals = _parse_q_processor(scheme)
    return {k: vals.get(g) for k, g in _PROC_GUIDS.items()}




def cpu_per_core():
    """1s：每逻辑处理器占用(%) 与 实时频率(MHz)（PDH，任务管理器同源）。

    刚建/重建 PDH 查询后的第一次调用**不返回数**（`% Processor Utility` 这类
    百分比计数器要两个采样点才有真实差值，open 里的基线 collect 与紧随其后的
    collect 间隔太短，会得到假 0.0）→ 返回 None（UI 保持「…」），下一拍才有值。
    """
    conn = _cpu_conn_get()
    q = conn.get("q")
    if not q:
        return None
    # ⚠️ collect 必须与 _cpu_conn_get 里的 close 互斥：否则 8 秒超时后并发时，
    # 另一线程在 TTL 过期 close 了 PDH 句柄，这里正 PdhCollectQueryData 已 close
    # 的句柄 → 偶发 segfault（cputune 页踩过）。加锁把两者串行化。
    with _cpu_lock:
        if not conn.get("warm", False):
            # 首拍只标记：open() 里已丢一次基线，够 1s 后再 collect 差值才真
            conn["warm"] = True
            return None
        vals = q.collect_and_read()
    base = conn.get("base_mhz") or 0
    cores = []
    for inst in conn.get("insts") or []:
        util = vals.get("\\Processor Information(%s)\\%% Processor Utility" % inst)
        perf = vals.get("\\Processor Information(%s)\\%% Processor Performance" % inst)
        try:
            idx = int(inst.split(",")[-1])
        except Exception:
            idx = -1
        freq = base * (perf or 0.0) / 100.0 if perf is not None else None
        try:
            _grp = int(inst.split(",")[0])
        except Exception:
            _grp = 0
        cores.append({"id": idx, "group": _grp, "util": util, "mhz": freq})
    cores.sort(key=lambda c: (c.get("group", 0), c["id"]))
    return {"cores": cores, "base_mhz": base}


_cpu_conn = {"t": 0.0, "q": None, "insts": [], "base_mhz": 0, "warm": False}
_CPU_CONN_TTL = 120.0
_cpu_lock = threading.Lock()
# CPU 逻辑核实例名（"0,0" / "0,1" ...）只枚举一次：核心数在进程运行期不变，
# 永久缓存避免 120s TTL 过期重建连接时重复跑 ~4.8s 的 PowerShell Get-Counter。
_cpu_insts_cache = None


def _cpu_conn_get():
    global _cpu_insts_cache
    now = time.time()
    with _cpu_lock:
        if now - _cpu_conn["t"] <= _CPU_CONN_TTL and _cpu_conn["q"] is not None:
            return _cpu_conn
        if _cpu_conn["q"]:
            _cpu_conn["q"].close()
            _cpu_conn["q"] = None
        if _cpu_insts_cache is None:
            insts = [i for i in pdh_instances("Processor Information")
                     if re.match(r"^\d+,\d+$", i)]
            # 枚举失败（空）不缓存，下次重试；成功才永久缓存
            _cpu_insts_cache = insts if insts else []
        insts = _cpu_insts_cache
        paths = []
        for i in insts:
            paths.append("\\Processor Information(%s)\\%% Processor Utility" % i)
            paths.append("\\Processor Information(%s)\\%% Processor Performance" % i)
        q = _PdhQuery(paths)
        base = 0
        try:
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                               r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            base = int(winreg.QueryValueEx(k, "~MHz")[0])
            winreg.CloseKey(k)
        except OSError:
            pass
        if q.open():
            _cpu_conn.update(t=now, q=q, insts=insts, base_mhz=base, warm=False)
        else:
            _cpu_conn.update(t=now, q=None, insts=[], base_mhz=base, warm=False)
        return _cpu_conn




# ---- 重启进「高级启动」（Windows 恢复环境） ---------------------------------
# 用途：不进系统设置也能直接进 Windows 恢复环境 —— 和「电脑**多次启动失败后
# 自动跳出来的那个修复界面**」是同一个环境。里面有：
#   启动修复 / 启动设置（可选安全模式）/ 系统还原 / 命令提示符 / UEFI 固件设置
#
# ⚠️ 刻意**不用 `/t 0`**：这不是关机脚本，而是要用户**先保存工作**。留 30 秒
#    倒计时，界面上同时给「取消重启」（`shutdown /a`）。
# ⚠️ 刻意**不加 `/f`**：有未保存的文档时应该让系统自己提示，而不是硬关掉。
REBOOT_FLAG = "/o"                 # shutdown /r /o → 重启后进「高级启动」
REBOOT_NAME = "「高级启动」"
REBOOT_DELAY_SECS = 30


def reboot_to(delay=None):
    """安排一次「重启并进入「高级启动」」。返回 {ok, name, delay, err}。

    `shutdown /r /o` 是 Microsoft 官方给出的进 Windows RE 的方式之一，
    与 Shift+重启、「设置 → 系统 → 恢复 → 立即重新启动」等价。

    ⚠️ **不只看返回码**：`shutdown` 失败时会把原因写在输出里（权限不足、策略
    禁用等），只看 rc 会把失败当成功 —— 而「以为会重启、结果什么都没发生」
    在这里是最糟的结果。
    """
    secs = REBOOT_DELAY_SECS if delay is None else max(0, int(delay))
    rc, out = run(["shutdown", "/r", REBOOT_FLAG, "/t", str(secs)], timeout=20)
    txt = (out or "").strip()
    if rc == 0 and not txt:
        return {"ok": True, "name": REBOOT_NAME, "delay": secs, "err": ""}
    return {"ok": False, "name": REBOOT_NAME, "delay": secs,
            "err": (txt.splitlines()[0][:140] if txt else
                    "shutdown 返回码 %s 且没有输出" % rc)}


def cancel_reboot():
    """取消已安排的重启（`shutdown /a`）。没有待执行的重启时**如实**返回失败。"""
    rc, out = run(["shutdown", "/a"], timeout=20)
    txt = (out or "").strip()
    if rc == 0:
        return {"ok": True, "err": ""}
    return {"ok": False, "err": (txt.splitlines()[0][:140] if txt else
                                 "取消失败（返回码 %s）" % rc)}


def logoff_now():
    """注销当前用户（`shutdown /l`）。用于「全屏优化」这类 HKCU 改动生效。"""
    rc, out = run(["shutdown", "/l"], timeout=15)
    txt = (out or "").strip()
    if rc == 0:
        return {"ok": True, "msg": "已触发注销，重新登录后生效"}
    return {"ok": False, "msg": "注销失败：%s" % (txt.splitlines()[0][:140]
                                               if txt else "返回码 %s" % rc)}


def restart_explorer():
    """重启资源管理器（结束 explorer.exe 后重新拉起），用于「全屏优化」免注销生效。

    explorer 被结束后 shell 会自动重启，这里再显式启动一次兜底；best-effort。
    """
    if run is None:
        return {"ok": False, "msg": "当前环境无法执行命令"}
    rc1, out1 = run(["taskkill", "/f", "/im", "explorer.exe"], timeout=20)
    time.sleep(0.8)
    run(["explorer.exe"], timeout=10)
    if rc1 == 0:
        return {"ok": True, "msg": "已重启资源管理器（任务栏闪一下属正常）"}
    brief = (out1 or "").strip().splitlines()
    return {"ok": False, "msg": "结束 explorer 失败：%s"
            % (brief[0][:140] if brief else "返回码 %s" % rc1)}


MEM_PRIORITY_NAMES = {0: "很低", 1: "低", 2: "普通", 3: "中", 4: "高", 5: "很高"}
IO_PRIORITY_NAMES = {0: "很低", 1: "低", 2: "普通", 3: "高", 4: "很高"}
PRIORITY_CLASS_NAMES = {
    0x00000040: "空闲", 0x00004000: "低于普通", 0x00000020: "普通",
    0x00008000: "高于普通", 0x00000080: "高", 0x00000100: "实时",
}






def _thread_ids(pid):
    """枚举某进程的所有线程 ID（CreateToolhelp32Snapshot）。"""
    class THREADENTRY32(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD),
                    ("th32ThreadID", wt.DWORD), ("th32OwnerProcessID", wt.DWORD),
                    ("tpBasePri", wt.LONG), ("tpDeltaPri", wt.LONG),
                    ("dwFlags", wt.DWORD)]

    k32 = _k32
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    snap = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPTHREAD, 0)
    if _bad_handle(snap):
        return []
    out = []
    try:
        te = THREADENTRY32()
        te.dwSize = ctypes.sizeof(THREADENTRY32)
        ok = k32.Thread32First(ctypes.c_void_p(snap), ctypes.byref(te))
        while ok:
            if int(te.th32OwnerProcessID) == int(pid):
                out.append(int(te.th32ThreadID))
            ok = k32.Thread32Next(ctypes.c_void_p(snap), ctypes.byref(te))
    except Exception:
        pass
    finally:
        k32.CloseHandle(ctypes.c_void_p(snap))
    return out












def _foreground_pid():
    """当前前台窗口所属进程 PID（拿不到返回 0）。"""
    try:
        u32 = ctypes.windll.user32
        u32.GetForegroundWindow.restype = ctypes.c_void_p
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return 0
        pid = wt.DWORD(0)
        u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p,
                                                 ctypes.POINTER(wt.DWORD)]
        u32.GetWindowThreadProcessId.restype = wt.DWORD
        u32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0




def process_sched_state(pid):
    """读回进程当前调度状态（亲和掩码 / 优先级类 / 内存优先级）。"""
    k32, h = _open_process(pid, _PROCESS_QUERY_LIMITED_INFORMATION | 0x0400)
    if not h:
        return {"ok": False,
                "err": "无法打开该进程（受系统保护或已退出）。"}
    try:
        pmask = ctypes.c_size_t(0)
        smask = ctypes.c_size_t(0)
        k32.GetProcessAffinityMask(ctypes.c_void_p(h), ctypes.byref(pmask),
                                   ctypes.byref(smask))
        prio = int(k32.GetPriorityClass(ctypes.c_void_p(h)))
        mem = None
        try:
            class MEMORY_PRIORITY_INFORMATION(ctypes.Structure):
                _fields_ = [("MemoryPriority", wt.ULONG)]
            info = MEMORY_PRIORITY_INFORMATION()
            if k32.GetProcessInformation(ctypes.c_void_p(h), 0,
                                         ctypes.byref(info), ctypes.sizeof(info)):
                mem = int(info.MemoryPriority)
        except Exception:
            pass
        return {"ok": True, "affinity": int(pmask.value),
                "system_mask": int(smask.value), "priority": prio,
                "priority_name": PRIORITY_CLASS_NAMES.get(prio, str(prio)),
                "memory_priority": mem,
                "memory_name": (MEM_PRIORITY_NAMES.get(mem, "—")
                                if mem is not None else "—")}
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


# 预设显卡名（按分组维护，界面用分隔线分组显示）。
# `GPU_ALIAS_PRESETS` 是拍平后的全量清单 —— 单一数据源，别单独改它。
GPU_ALIAS_GROUPS = [
    ("NVIDIA GeForce · 桌面（RTX 50 / 40）", [
        "NVIDIA GeForce RTX 5090", "NVIDIA GeForce RTX 5080",
        "NVIDIA GeForce RTX 5070", "NVIDIA GeForce RTX 4090",
        "NVIDIA GeForce RTX 4060",
    ]),
    ("NVIDIA GeForce · 桌面（RTX 30 / 20 / 16）", [
        "NVIDIA GeForce RTX 3080", "NVIDIA GeForce RTX 3060",
        "NVIDIA GeForce RTX 2080 Ti", "NVIDIA GeForce GTX 1660 SUPER",
    ]),
    ("NVIDIA GeForce · 入门 / 老卡（GTX 10 / 9 / 7）", [
        "NVIDIA GeForce GTX 1080 Ti", "NVIDIA GeForce GTX 1070",
        "NVIDIA GeForce GTX 1060", "NVIDIA GeForce GTX 1050 Ti",
        "NVIDIA GeForce GT 1030", "NVIDIA GeForce GTX 960",
        "NVIDIA GeForce GTX 750 Ti",
    ]),
    ("NVIDIA · 笔记本 / 专业卡", [
        "NVIDIA GeForce RTX 4090 Laptop GPU", "NVIDIA GeForce RTX 3060 Laptop GPU",
        "NVIDIA RTX A4000",
    ]),
    ("AMD Radeon", [
        "AMD Radeon RX 7900 XTX", "AMD Radeon RX 7800 XT",
        "AMD Radeon RX 6800 XT", "AMD Radeon RX 6700 XT",
        "AMD Radeon RX 6600", "AMD Radeon RX 580",
    ]),
    ("Intel 核显 / Arc 独显", [
        "Intel(R) Arc(TM) B580 Graphics", "Intel(R) Arc(TM) A770 Graphics",
        "Intel(R) Iris(R) Xe Graphics", "Intel(R) UHD Graphics 770",
        "Intel(R) UHD Graphics 630",
    ]),
]
GPU_ALIAS_PRESETS = [n for _grp, _names in GPU_ALIAS_GROUPS for n in _names]


def _gpu_backup_load():
    try:
        with open(_GPU_BACKUP_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _gpu_backup_save(d):
    try:
        with open(_GPU_BACKUP_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        return True
    except Exception:
        return False


def _gpu_ps(cmd, timeout=90):
    """跑一段 PowerShell 拿文本行。显卡「类键序号 ↔ 设备实例」的对应关系只存在于
    PnP 里（注册表没有现成的链接），所以这一处必须走 PowerShell。"""
    if run is None:
        return []
    rc, out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                  timeout=timeout)
    return [l.strip() for l in (out or "").splitlines() if l.strip()]


_GPU_INST_MAP_CACHE = None


def gpu_instance_map(force=False):
    """`类键序号 -> 设备实例 ID`（如 `0002` -> `PCI\\VEN_10DE&...\\4&3a37517a&0&0008`）。

    直接遍历注册表 `Enum\\`：每个设备实例子键的 `Driver` 值指向其类键路径
    （`{4d36e968-...}\\0002`），据此建立「类键序号 -> 实例 ID」映射。
    替代原 `Get-PnpDevice` + 逐设备 `Get-PnpDeviceProperty`（实测 8.5 秒），
    纯注册表遍历 ~0.02 秒。映射在一次运行内基本不变，缓存；`force=True` 强制重查。
    """
    global _GPU_INST_MAP_CACHE
    if _GPU_INST_MAP_CACHE is not None and not force:
        return dict(_GPU_INST_MAP_CACHE)
    out = {}
    if winreg is not None:
        guid = _GPU_CLASS.rsplit("\\", 1)[-1]          # {4d36e968-...}
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SYSTEM\CurrentControlSet\Enum") as ek:
                for enumi in range(winreg.QueryInfoKey(ek)[0]):
                    enum_name = winreg.EnumKey(ek, enumi)
                    try:
                        dk = winreg.OpenKey(ek, enum_name)
                    except OSError:
                        continue
                    try:
                        for di in range(winreg.QueryInfoKey(dk)[0]):
                            dev = winreg.EnumKey(dk, di)
                            try:
                                kk = winreg.OpenKey(dk, dev)
                            except OSError:
                                continue
                            try:
                                for ii in range(winreg.QueryInfoKey(kk)[0]):
                                    inst = winreg.EnumKey(kk, ii)
                                    drv = ""
                                    try:
                                        ik = winreg.OpenKey(kk, inst)
                                        drv = winreg.QueryValueEx(ik, "Driver")[0]
                                        winreg.CloseKey(ik)
                                    except OSError:
                                        pass
                                    if guid in (drv or ""):
                                        idx = drv.rsplit("\\", 1)[-1]
                                        if re.fullmatch(r"\d{4}", idx):
                                            out[idx] = "%s\\%s\\%s" % (
                                                enum_name, dev, inst)
                            finally:
                                winreg.CloseKey(kk)
                    finally:
                        winreg.CloseKey(dk)
        except OSError:
            pass
    _GPU_INST_MAP_CACHE = dict(out)
    return out


def _gpu_read_str(sk, name):
    """读一个「文本型」值 → (文本, 原类型)。
    """
    v, t = winreg.QueryValueEx(sk, name)
    if t == winreg.REG_BINARY:
        if not isinstance(v, bytes):
            raise OSError("二进制值类型异常")
        txt = v.decode("utf-16le", "ignore").rstrip("\x00")
        # 可打印比例过低 → 是纯二进制数据，不是名字
        if not txt or sum(1 for c in txt if c.isprintable()) < len(txt) * 0.6:
            raise OSError("该二进制值不是文本")
        return txt, t
    if isinstance(v, str):
        return v, t
    raise OSError("不是字符串值")


def _gpu_encode(text, vtype):
    """按**原来的类型**写回去：REG_BINARY 时编码成 UTF-16LE（带结尾 NUL）。"""
    if vtype == winreg.REG_BINARY:
        return (text + "\x00").encode("utf-16le")
    return text


def _gpu_write_name(sk, name, old_type, new_name):
    """写一个名字值；老值不存在时（old_type=None）按 REG_SZ 新建。"""
    winreg.SetValueEx(sk, name, 0,
                      old_type if old_type is not None else winreg.REG_SZ,
                      _gpu_encode(new_name, old_type))
    got, _t = _gpu_read_str(sk, name)
    return got == new_name          # 回读复核


def _gpu_open(path, write=True):
    return winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0,
                          winreg.KEY_READ | (winreg.KEY_WRITE if write else 0))


def gpu_adapters():
    """枚举显卡驱动实例 → [{index, name, vendor, alias, backup}]。"""
    if winreg is None:
        return []
    out = []
    bk = _gpu_backup_load()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _GPU_CLASS) as k:
            n = winreg.QueryInfoKey(k)[0]
            for i in range(n):
                sub = winreg.EnumKey(k, i)
                if not re.match(r"^\d{4}$", sub):
                    continue
                try:
                    with winreg.OpenKey(k, sub) as sk:
                        def q(v, _sk=sk):
                            try:
                                return winreg.QueryValueEx(_sk, v)[0]
                            except OSError:
                                return ""
                        name = q("DriverDesc") or ""
                        if not name:
                            continue
                        rec = bk.get(sub) or {}
                        out.append({"index": sub, "name": name,
                                    "vendor": q("ProviderName") or "",
                                    "alias": rec.get("alias") or "",
                                    "backup": bool(rec.get("where") or rec.get("values"))})
                except OSError:
                    continue
    except FileNotFoundError:
        return []
    out.sort(key=lambda x: x["index"])
    return out


def _gpu_targets(index):
    """要写的所有位置 → ([(标签, 注册表路径, 值名, 是否允许新建)], 设备实例 ID)。

    实测四处都可能被当成「名字的来源」：
      1. 类键 `Control\\Class\\{4d36e968-…}\\NNNN` —— 类安装器 / 部分程序读它
      2. `Enum\\<设备实例>\\DeviceDesc` —— **设备管理器读这里**（老实现漏了）
      3. `Enum\\<设备实例>\\FriendlyName` —— 存在时**优先于** DeviceDesc；
         原本没有就新建（设备管理器「重命名硬件」写的就是它）
      4. `Control\\Video\\{GUID}\\0000\\DriverDesc` —— 显示驱动配置，能对上号就顺带改
    """
    idx = str(index).zfill(4)
    out = []
    inst = gpu_instance_map().get(idx)
    if inst:
        out.append(("设备实例 DeviceDesc", _GPU_ENUM + "\\" + inst, "DeviceDesc", False))
        out.append(("设备实例 FriendlyName", _GPU_ENUM + "\\" + inst, "FriendlyName", True))
    cur = ""
    try:
        with _gpu_open(_GPU_CLASS + "\\" + idx, write=False) as sk:
            cur = winreg.QueryValueEx(sk, "DriverDesc")[0]
    except OSError:
        pass
    if cur:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _GPU_VIDEO) as vk:
                cnt = winreg.QueryInfoKey(vk)[0]
                for i in range(cnt):
                    g = winreg.EnumKey(vk, i)
                    try:
                        with winreg.OpenKey(vk, g + "\\0000") as gk:
                            if winreg.QueryValueEx(gk, "DriverDesc")[0] == cur:
                                out.append(("显示驱动配置", _GPU_VIDEO + "\\" + g + "\\0000",
                                            "DriverDesc", False))
                                break
                    except OSError:
                        continue
        except OSError:
            pass
    return out, inst


def _gpu_label(path, name):
    """给用户看的短位置名（别把整条注册表路径糊上去）。"""
    if path.startswith(_GPU_ENUM):
        return "设备实例 " + name
    if path.startswith(_GPU_VIDEO):
        return "显示驱动配置"
    return name






def _pnputil_failed(rc, out):
    """判断 pnputil 是否真的失败（PowerShell 之外很多命令失败时 rc 仍是 0）。"""
    txt = (out or "").strip()
    low = txt.lower()
    return (rc != 0
            or any(k in txt for k in ("失败", "错误", "无法"))
            or any(k in low for k in ("failed", "error", "not found")))


def driver_find_infs(dir_path, limit=500):
    """递归找出备份目录里的所有 `.inf`（驱动备份就是一堆 .inf + .sys / .cat）。
    """
    out = []
    root = str(dir_path or "")
    if not root or not os.path.isdir(root):
        return out
    try:
        for cur, dirs, files in os.walk(root):
            dirs.sort()
            for fn in sorted(files):
                if fn.lower().endswith(".inf"):
                    out.append(os.path.join(cur, fn))
                    if limit and len(out) >= int(limit):
                        return out
    except OSError:
        return out                      # 读一半权限不够：返回已找到的，不抛
    return out


def driver_restore(dir_path, on_each=None, timeout=120):
    """从备份目录把驱动装回系统（`pnputil /add-driver "<inf>" /install`）。
    ⚠️ **这是写操作**：会真的向系统安装 / 更新驱动，不只是读取。调用方（界面）
    必须先让用户二次确认，再调这里。装错版本可能导致设备异常甚至无法启动，
    所以界面上建议用户先建系统还原点。

            ⚠️ 在**工作线程**里被调用 —— 别在里面直接碰 Qt 控件。
        timeout: 单个 INF 的超时秒数（签名校验慢、盘慢时十几秒很正常）。

    """
    res = {"ok": False, "total": 0, "done": 0, "failed": [], "msg": ""}
    root = str(dir_path or "")
    if not root or not os.path.isdir(root):
        res["msg"] = "目录不存在：%s" % (root or "（空）")
        return res
    infs = driver_find_infs(root)
    res["total"] = len(infs)
    if not infs:
        res["msg"] = "该目录下没有找到 .inf 文件（选错目录了？）"
        return res
    # 装驱动是写系统目录 + 注册表，没管理员权限必然全失败；提前说清，别白跑 N 次
    if not is_admin():
        res["msg"] = "安装驱动需要管理员权限，请以管理员身份重新运行本程序"
        return res
    done = 0
    for i, inf in enumerate(infs, 1):
        # ⚠️ 必须用参数列表：`run` 内部把 list 直接交给 subprocess.run（不经 shell），
        # 备份路径常带空格 / 中文 / `&`，拼成 shell 字符串会被截断或拆成两条命令。
        rc, out = run(["pnputil", "/add-driver", inf, "/install"], timeout=timeout)
        ok = not _pnputil_failed(rc, out)
        if ok:
            done += 1
        else:
            # 错误摘要只取前 80 字符：pnputil 的完整输出是几百行，弹窗放不下
            brief = " ".join((out or "").split())[:80] or ("返回码 %s" % rc)
            res["failed"].append({"inf": os.path.basename(inf), "path": inf,
                                 "err": brief})
        res["done"] = done
        if on_each is not None:
            try:
                on_each(i, len(infs), inf, {"ok": ok, "out": out, "rc": rc})
            except Exception:
                pass                    # 回调里的异常绝不能打断安装循环
    res["ok"] = bool(done) and not res["failed"]
    if done:
        res["msg"] = "已装回 %d 个驱动" % done + (
            "，%d 个失败" % len(res["failed"]) if res["failed"] else "，全部成功")
    else:
        res["msg"] = "一个都没装上：%d 个 .inf 全部失败（详见失败列表）" % len(infs)
    return res


def gpu_restart_device(index):
    """让改名**立刻生效**：只重启这一个显示设备（不用重启电脑）。
    ⚠️ 屏幕会闪一下/黑一两秒，正常现象。

    """
    idx = str(index).zfill(4)
    inst = gpu_instance_map().get(idx)
    if not inst:
        return {"ok": False, "msg": "找不到该显卡的设备实例 ID，无法免重启生效"}
    if run is None:
        return {"ok": False, "msg": "当前环境无法执行命令"}
    ver = win_version()
    modern = ver["is_win11"] or (ver["is_win10"] and ver["build"] >= 19041)
    if modern:
        rc, out = run(["pnputil", "/restart-device", inst], timeout=150)
        txt = (out or "").strip()
        if not _pnputil_failed(rc, out):
            return {"ok": True,
                    "msg": "已重启显卡驱动 —— 现在去设备管理器 / 任务管理器看。"}
        return {"ok": False,
                "msg": "重启设备没成功：%s\n\n可手动执行：\n  pnputil /restart-device \"%s\"\n"
                       "或直接重启电脑。" % (txt.splitlines()[0][:160] if txt
                                           else "返回码 %s 且没有输出" % rc, inst)}
    # ---- 旧版回退：禁用 → 等 0.8s → 启用 ----
    # ⚠️ 微软文档里 /restart-device、/disable-device、/enable-device 三个开关**都是
    # Win10 2004 (19041) 一起引入的**，所以 Win10 1909 及更早系统上这条分支实际是
    # 死路（第一条命令就会被拒），功能自检也已据此把老系统判成 unsupported。
    # 保留它只为兼容未来/异常情况；真走到这里，第一条命令失败会明确报错，不会静默。
    rc1, o1 = run(["pnputil", "/disable-device", inst], timeout=150)
    t1 = (o1 or "").strip()
    if _pnputil_failed(rc1, o1):
        return {"ok": False,
                "msg": "禁用显示设备失败：%s\n\n请到设备管理器 → 显示适配器 → "
                       "右键 → 禁用设备，再右键 → 启用设备。" %
                       (t1.splitlines()[0][:160] if t1 else "返回码 %s" % rc1)}
    time.sleep(0.8)
    rc2, o2 = run(["pnputil", "/enable-device", inst], timeout=150)
    t2 = (o2 or "").strip()
    if _pnputil_failed(rc2, o2):
        # 这一步失败最危险：设备已经禁用，屏幕可能是黑的 —— 必须把话说到最重。
        return {"ok": False,
                "msg": "显示设备已被禁用，但重新启用失败！请立即打开设备管理器 → "
                       "显示适配器 → 右键显示适配器 → 启用设备。\n原始输出：%s" %
                       (t2.splitlines()[0][:160] if t2 else "返回码 %s" % rc2)}
    return {"ok": True,
            "msg": "已重启显卡驱动（旧版系统：禁用→启用）—— 屏幕闪烁属正常现象。"}


def gpu_current_wmi_names():
    """系统**现在实际报**的显卡名（设备管理器 / 任务管理器同源），用来验证改完生效没。"""
    ps = ("Get-CimInstance Win32_VideoController | "
          "ForEach-Object { $_.Name + '||' + $_.PNPDeviceID }")
    out = []
    for line in _gpu_ps(ps):
        if "||" in line:
            nm, pnp = line.split("||", 1)
            out.append({"name": nm.strip(), "pnp": pnp.strip()})
    return out


# ---- GPU 性能开关（硬件加速 GPU 调度 HAGS / 全屏优化 FSE）----------------
# 两个都是「读三态 + 切换 + 回读复核 + 重启/注销提示」的注册表开关。
# 键不存在 = 系统默认（第三态，**别当「关」**）。写之前先把原值备份进
# `WinToolbox_Data\state\gpu_switch.json`，回读一致才算成功，可还原。
_GPU_HAGS_KEY = r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers"
_GPU_HAGS_VALUE = "HwSchMode"            # 2=开 1=关 缺省=系统默认
_GPU_FSE_KEY = r"System\GameConfigStore"
_GPU_FSE_VALUE = "GameDVR_FSEBehaviorMode"  # 0=默认(全屏优化开) 2=禁用全屏优化
_GPU_LLM_KEY = r"SYSTEM\CurrentControlSet\Services\nvlddmkm\FTS"
_GPU_LLM_VALUE = "EnableFrameQueue"      # 0=禁用帧队列(最低延迟) 1=默认 2=自适应
# NVIDIA 最大性能偏好：禁用 PowerMizer 动态降频，让显卡保持最高性能态。
# 键在显示适配器类下的具体 000X 子键（需枚举 DriverDesc 找 NVIDIA），故用辅助函数动态定位。
_NVIDIA_CLASS_BASE = (r"SYSTEM\CurrentControlSet\Control\Class"
                      r"\{4d36e968-e325-11ce-bfc1-08002be10318}")
_NVIDIA_MAXPERF_VALUE = "PowerMizerEnable"  # 0=禁用降频(最大性能) 1=默认(允许降频)
_GPU_SWITCH_STATE = os.path.join(DATA, "gpu_switch.json")


def _gpu_switch_load():
    """读 gpu_switch 备份记录（缺失 / 损坏一律返回空 dict，不让读卡住）。"""
    out = {}
    try:
        if os.path.exists(_GPU_SWITCH_STATE):
            with open(_GPU_SWITCH_STATE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                out = data
    except Exception:
        out = {}
    return out


def _gpu_switch_save(rec):
    """写 gpu_switch 备份记录（建目录，小文件直接落盘）。"""
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(_GPU_SWITCH_STATE, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def _gpu_switch_read(hive, key, value, on_val, off_val):
    """三态读一个 GPU 开关。

    返回 {state, exists, raw, typ}：
      state=True  → 开（raw == on_val）
      state=False → 关（raw == off_val）
      state=None  → 键不存在（系统默认）或读到既非开也非关的异常值
    """
    exists, typ, data = reg_read("%s\\%s" % (hive, key), value)
    if not exists:
        return {"state": None, "exists": False, "raw": None, "typ": None}
    try:
        raw = int(data)
    except (TypeError, ValueError):
        raw = data
    if isinstance(raw, int):
        if raw == int(on_val):
            return {"state": True, "exists": True, "raw": raw, "typ": typ}
        if raw == int(off_val):
            return {"state": False, "exists": True, "raw": raw, "typ": typ}
    return {"state": None, "exists": True, "raw": raw, "typ": typ}


def _gpu_switch_backup(name, hive, key, value):
    """切换前把原值备份进 gpu_switch.json。返回是否成功落盘。"""
    exists, typ, data = reg_read("%s\\%s" % (hive, key), value)
    rec = {"name": name, "hive": hive, "key": key, "value": value,
           "existed": bool(exists),
           "type": typ if exists else None,
           "raw": _snap_value(data) if exists else None,
           "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
    allrec = _gpu_switch_load()
    allrec[name] = rec
    return _gpu_switch_save(allrec)


def _gpu_switch_backup_multi(name, entries):
    """备份多个注册表值（不同键/值都行）。entries 是 [(hive, key, value), ...]。

    与 _gpu_switch_backup 同文件、同还原入口（_gpu_switch_restore 按 multi 标志
    分发），避免「写多键却只备一个键」的还原不完整坑。返回是否成功落盘。
    """
    rec_entries = []
    for hive, key, value in entries:
        exists, typ, data = reg_read("%s\\%s" % (hive, key), value)
        rec_entries.append({"hive": hive, "key": key, "value": value,
                            "existed": bool(exists),
                            "type": typ if exists else None,
                            "raw": _snap_value(data) if exists else None})
    rec = {"name": name, "multi": True, "entries": rec_entries,
           "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
    allrec = _gpu_switch_load()
    allrec[name] = rec
    return _gpu_switch_save(allrec)


_SWITCH_LABELS = {
    "HAGS": "硬件加速 GPU 调度",
    "FSE": "全屏优化",
    "LLM": "NVIDIA 低延迟",
    "MAXPERF": "NVIDIA 最大性能",
    "NTFS_LASTACCESS": "禁用 NTFS 最后访问更新",
    "NTFS_8DOT3": "禁用 8.3 短文件名",
    "TIMESLICE": "前台时间片",
    "MITIGATION": "CPU 软件缓解",
    "MMCSS": "MMCSS 低延迟音频",
    "WER": "关闭 Windows 错误报告",
    "DELOPT": "关闭传递优化",
    "THUMB": "禁用缩略图缓存",
    "FEEDS": "关闭资讯和兴趣",
    "MAINT": "关闭自动维护",
    "FBOOT": "关闭快速启动",
    "DUMP": "关闭蓝屏转储",
    "AUTODELAY": "关闭启动延迟",
    "MPO": "关闭 MPO（多平面覆盖）",
    "LOCKSCREEN": "禁用锁屏",
}


def _record_switch_undo(name):
    """写成功后把备份的原值快照记进撤销中心（失败静默，不阻断写操作）。"""
    try:
        from services.history import record_undo
        rec = _gpu_switch_load().get(name)
        if not rec:
            return
        if rec.get("multi"):
            entries = rec.get("entries") or []
        else:
            entries = [{"hive": rec.get("hive"), "key": rec.get("key"),
                        "value": rec.get("value"), "existed": rec.get("existed"),
                        "type": rec.get("type"), "raw": rec.get("raw")}]
        label = _SWITCH_LABELS.get(name, name)
        record_undo(label, "reg_multi", {"entries": entries},
                    source="性能开关", detail="还原到本次修改前的值")
    except Exception:
        pass                        # 刻意静默：记账失败不阻断写操作


def _gpu_switch_set(name, hive, key, value, target, on_val, off_val):
    """写一个 GPU 开关：备份原值 → 写 → 回读复核（回读一致才算成功）。"""
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    if not _gpu_switch_backup(name, hive, key, value):
        return {"ok": False,
                "msg": "备份原值失败，为安全起见未执行（检查 %s 是否可写）"
                       % _GPU_SWITCH_STATE}
    try:
        reg_write("%s\\%s" % (hive, key), value, "REG_DWORD", int(target))
    except OSError as e:
        return {"ok": False, "msg": "写入注册表失败：%s" % e}
    cur = _gpu_switch_read(hive, key, value, on_val, off_val)
    if not cur["exists"] or cur["raw"] != int(target):
        return {"ok": False,
                "msg": "回读复核不一致：写了 %s 但读到 %s" % (target, cur["raw"])}
    _record_switch_undo(name)
    return {"ok": True, "state": cur["state"], "msg": "已写入 %s=%s" % (value, target)}


def _gpu_switch_restore(name):
    """从 gpu_switch.json 还原原值（原本不存在则删除该值）。成功后移除记录。

    支持两种备份：单值（_gpu_switch_backup）与多值（_gpu_switch_backup_multi）。
    """
    allrec = _gpu_switch_load()
    rec = allrec.get(name)
    if not rec:
        return {"ok": False, "msg": "没有 %s 的备份记录，无需还原" % name}
    # 多值还原：逐条还原，一条失败不影响其余
    if rec.get("multi"):
        errs = []
        for e in rec.get("entries") or []:
            hive, key, value = e.get("hive"), e.get("key"), e.get("value")
            if not hive or not key or not value:
                errs.append("备份记录缺字段")
                continue
            try:
                if e.get("existed"):
                    typ = e.get("type") or "REG_DWORD"
                    raw = _snap_value(e.get("raw"))
                    reg_write("%s\\%s" % (hive, key), value, typ, raw)
                    exists2, _t2, data2 = reg_read("%s\\%s" % (hive, key), value)
                    if not exists2 or str(_snap_value(data2)) != str(raw):
                        errs.append("%s\\%s：回读复核不一致" % (key, value))
                else:
                    reg_delete("%s\\%s" % (hive, key), value)
                    exists2, _t2, _d2 = reg_read("%s\\%s" % (hive, key), value)
                    if exists2:
                        errs.append("%s\\%s：删除后仍存在" % (key, value))
            except (OSError, ValueError, TypeError) as ex:
                errs.append("%s\\%s：%s" % (key, value, ex))
        ok = not errs
        if ok:
            allrec.pop(name, None)
            _gpu_switch_save(allrec)
        return {"ok": ok, "msg": "" if ok else "；".join(errs)}
    # 单值还原（原逻辑不变）
    hive, key, value = rec.get("hive"), rec.get("key"), rec.get("value")
    if not hive or not key or not value:
        return {"ok": False, "msg": "备份记录不完整，无法还原"}
    try:
        if rec.get("existed"):
            reg_write("%s\\%s" % (hive, key), value, "REG_DWORD", int(rec.get("raw")))
        else:
            reg_delete("%s\\%s" % (hive, key), value)
    except (OSError, ValueError, TypeError) as e:
        return {"ok": False, "msg": "还原失败：%s" % e}
    cur = _gpu_switch_read(hive, key, value, 2, 1)
    if rec.get("existed"):
        ok = cur["exists"] and str(cur["raw"]) == str(rec.get("raw"))
    else:
        ok = not cur["exists"]
    if not ok:
        return {"ok": False, "msg": "还原后回读复核不一致"}
    allrec.pop(name, None)
    _gpu_switch_save(allrec)
    return {"ok": True, "msg": "已还原 %s 为原值" % name}


def gpu_hags_get():
    """硬件加速 GPU 调度（HAGS）三态读：True 开 / False 关 / None 未设置。"""
    return _gpu_switch_read("HKLM", _GPU_HAGS_KEY, _GPU_HAGS_VALUE, 2, 1)


def gpu_hags_set(on):
    """切换 HAGS：on=True 写 2（开），on=False 写 1（关）。切换后需重启生效。"""
    return _gpu_switch_set("HAGS", "HKLM", _GPU_HAGS_KEY, _GPU_HAGS_VALUE,
                           2 if on else 1, 2, 1)


def gpu_hags_restore():
    """把 HAGS 还原为切换前的原值。"""
    return _gpu_switch_restore("HAGS")


def gpu_fse_get():
    """全屏优化三态读：True=禁用全屏优化(2)，False=默认(0)，None=未设置。"""
    return _gpu_switch_read("HKCU", _GPU_FSE_KEY, _GPU_FSE_VALUE, 2, 0)


def gpu_fse_set(on):
    """切换全屏优化：on=True 写 2（禁用全屏优化），on=False 写 0（默认）。"""
    return _gpu_switch_set("FSE", "HKCU", _GPU_FSE_KEY, _GPU_FSE_VALUE,
                           2 if on else 0, 2, 0)


def gpu_fse_restore():
    """把全屏优化还原为切换前的原值。"""
    return _gpu_switch_restore("FSE")


def gpu_llm_get():
    """NVIDIA 低延迟模式三态读：True=最低延迟(EnableFrameQueue=0)，False=默认(1)，None=未设置。"""
    return _gpu_switch_read("HKLM", _GPU_LLM_KEY, _GPU_LLM_VALUE, 0, 1)


def gpu_llm_set(on):
    """切换 NVIDIA 低延迟：on=True 写 0（禁用帧队列，最低延迟），on=False 写 1（默认）。"""
    return _gpu_switch_set("LLM", "HKLM", _GPU_LLM_KEY, _GPU_LLM_VALUE,
                           0 if on else 1, 0, 1)


def gpu_llm_restore():
    """把 NVIDIA 低延迟还原为切换前的原值。"""
    return _gpu_switch_restore("LLM")


def _nvidia_class_key():
    """枚举显示适配器类，找 NVIDIA 显卡的注册表子键（含 000X）。找不到返回 None。"""
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _NVIDIA_CLASS_BASE,
                            0, winreg.KEY_READ) as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                if not sub.startswith("00"):
                    continue
                exists, _t, data = reg_read(
                    "HKLM\\%s\\%s" % (_NVIDIA_CLASS_BASE, sub), "DriverDesc")
                if exists and data and "nvidia" in str(data).lower():
                    return "%s\\%s" % (_NVIDIA_CLASS_BASE, sub)
    except OSError:
        return None
    return None


def gpu_maxperf_get():
    """读 NVIDIA 最大性能偏好三态：True=最大性能，False=默认，None=未找到/未设置。"""
    key = _nvidia_class_key()
    if key is None:
        return {"ok": True, "state": None, "label": "未找到 NVIDIA 显卡"}
    st = _gpu_switch_read("HKLM", key, _NVIDIA_MAXPERF_VALUE, 0, 1)
    if st["state"] is True:
        return {"ok": True, "state": True, "label": "最大性能（已禁用降频）"}
    if st["state"] is False:
        return {"ok": True, "state": False, "label": "默认（允许降频节能）"}
    if st["exists"]:
        return {"ok": True, "state": None, "label": "异常值：%s" % st["raw"]}
    return {"ok": True, "state": None, "label": "未设置（驱动默认）"}


def gpu_maxperf_set(on):
    """写 NVIDIA 最大性能偏好：on=True 禁用降频（最大性能），on=False 默认。"""
    key = _nvidia_class_key()
    if key is None:
        return {"ok": False, "msg": "未找到 NVIDIA 显卡，无法设置"}
    return _gpu_switch_set("MAXPERF", "HKLM", key, _NVIDIA_MAXPERF_VALUE,
                           0 if on else 1, 0, 1)


def gpu_maxperf_restore():
    """把 NVIDIA 最大性能偏好还原为切换前的原值。"""
    return _gpu_switch_restore("MAXPERF")


# ---- #8 前台/后台时间片比例（Win32PrioritySeparation） ----
_TIMESLICE_KEY = r"SYSTEM\CurrentControlSet\Control\PriorityControl"
_TIMESLICE_VALUE = "Win32PrioritySeparation"
_TIMESLICE_LABELS = {
    # 短时间片：响应快，游戏推荐（AA=10 短；BB=01 可变 / 10 固定；CC=比例）
    38: "短可变 + 前台 3:1（游戏推荐）",
    37: "短可变 + 前台 2:1",
    36: "短可变 + 前后台 1:1",
    42: "短固定 + 前台 3:1",
    41: "短固定 + 前台 2:1",
    40: "短固定 + 前后台 1:1",
    # 长时间片：吞吐优先，后台服务友好（AA=01 长）
    22: "长可变 + 前台 3:1",
    21: "长可变 + 前台 2:1",
    20: "长可变 + 前后台 1:1",
    26: "长固定 + 前台 3:1",
    25: "长固定 + 前台 2:1",
    24: "长固定 + 前后台 1:1（后台服务）",
}


def timeslice_get():
    """读前台/后台时间片比例。raw 为注册表原始值，label 为可读描述。"""
    exists, typ, data = reg_read("HKLM\\%s" % _TIMESLICE_KEY, _TIMESLICE_VALUE)
    if not exists:
        return {"ok": True, "raw": None, "label": "未设置（系统默认）"}
    try:
        raw = int(data)
    except (TypeError, ValueError):
        return {"ok": True, "raw": data, "label": "异常值：%s" % data}
    return {"ok": True, "raw": raw,
            "label": _TIMESLICE_LABELS.get(raw, "自定义值 %d" % raw)}


def timeslice_set(val):
    """写前台/后台时间片比例：备份原值 → 写 → 回读复核。切换后需重启生效。"""
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    try:
        val = int(val)
    except (TypeError, ValueError):
        return {"ok": False, "msg": "时间片值非法：%s" % val}
    if not _gpu_switch_backup("TIMESLICE", "HKLM", _TIMESLICE_KEY, _TIMESLICE_VALUE):
        return {"ok": False, "msg": "备份原值失败，为安全起见未执行"}
    try:
        reg_write("HKLM\\%s" % _TIMESLICE_KEY, _TIMESLICE_VALUE, "REG_DWORD", val)
    except OSError as e:
        return {"ok": False, "msg": "写入注册表失败：%s" % e}
    exists, typ, data = reg_read("HKLM\\%s" % _TIMESLICE_KEY, _TIMESLICE_VALUE)
    if not exists or int(data) != val:
        return {"ok": False, "msg": "回读复核不一致：写了 %s 但读到 %s" % (val, data)}
    _record_switch_undo("TIMESLICE")
    return {"ok": True, "raw": val,
            "label": _TIMESLICE_LABELS.get(val, "自定义值 %d" % val),
            "msg": "已写入，需重启生效"}


def timeslice_restore():
    """把时间片比例还原为写入前的值。"""
    return _gpu_switch_restore("TIMESLICE")


# ---- NTFS 文件系统开关（最后访问更新 / 8.3 短文件名）----
_NTFS_KEY = r"SYSTEM\CurrentControlSet\Control\FileSystem"
_NTFS_LASTACCESS_VALUE = "NtfsDisableLastAccessUpdate"  # 1=禁用(减少磁盘写入)
_NTFS_8DOT3_VALUE = "NtfsDisable8dot3NameCreation"       # 1=禁用(减少NTFS目录开销)

# ---- 音频设备保持唤醒（禁用省电）----
_AUDIO_CLASS_BASE = (r"SYSTEM\CurrentControlSet\Control\Class"
                     r"\{4d36e96c-e325-11ce-bfc1-08002be10318}")
_AUDIO_WAKE_VALUES = ("ConservationIdleTime", "IdlePowerState", "PerformanceIdleTime")
_AUDIO_WAKE_STATE = os.path.join(DATA, "audio_wake_backup.json")

# ---- MPO（多平面覆盖）只读检测 ----
_MPO_KEY = r"SOFTWARE\Microsoft\Windows\Dwm"
_MPO_VALUE = "OverlayTestMode"  # 5=已禁用MPO，不存在=默认启用


def ntfs_lastaccess_get():
    """读「禁用 NTFS 最后访问更新」三态。True=已禁用，False=默认，None=未设置。"""
    st = _gpu_switch_read("HKLM", _NTFS_KEY, _NTFS_LASTACCESS_VALUE, 1, 0)
    if st["state"] is True:
        return {"ok": True, "state": True, "label": "已禁用最后访问更新"}
    if st["state"] is False:
        return {"ok": True, "state": False, "label": "默认（记录最后访问时间）"}
    if st["exists"]:
        return {"ok": True, "state": None, "label": "异常值：%s" % st["raw"]}
    return {"ok": True, "state": None, "label": "未设置（系统默认）"}


def ntfs_lastaccess_set(on):
    """写「禁用 NTFS 最后访问更新」。on=True 禁用（减少磁盘写入），on=False 默认。"""
    return _gpu_switch_set("NTFS_LASTACCESS", "HKLM", _NTFS_KEY,
                           _NTFS_LASTACCESS_VALUE, 1 if on else 0, 1, 0)


def ntfs_lastaccess_restore():
    return _gpu_switch_restore("NTFS_LASTACCESS")


def ntfs_8dot3_get():
    """读「禁用 8.3 短文件名」三态。True=已禁用，False=默认，None=未设置。"""
    st = _gpu_switch_read("HKLM", _NTFS_KEY, _NTFS_8DOT3_VALUE, 1, 0)
    if st["state"] is True:
        return {"ok": True, "state": True, "label": "已禁用 8.3 短文件名"}
    if st["state"] is False:
        return {"ok": True, "state": False, "label": "默认（启用 8.3 短文件名）"}
    if st["exists"]:
        return {"ok": True, "state": None, "label": "异常值：%s" % st["raw"]}
    return {"ok": True, "state": None, "label": "未设置（系统默认）"}


def ntfs_8dot3_set(on):
    """写「禁用 8.3 短文件名」。on=True 禁用，on=False 默认。"""
    return _gpu_switch_set("NTFS_8DOT3", "HKLM", _NTFS_KEY,
                           _NTFS_8DOT3_VALUE, 1 if on else 0, 1, 0)


def ntfs_8dot3_restore():
    return _gpu_switch_restore("NTFS_8DOT3")


def _audio_powersettings_keys():
    """枚举音频设备（{4d36e96c...}）下所有含 PowerSettings 的子键。"""
    if winreg is None:
        return []
    keys = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _AUDIO_CLASS_BASE,
                            0, winreg.KEY_READ) as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                if not sub.startswith("00"):
                    continue
                ps = "%s\\%s\\PowerSettings" % (_AUDIO_CLASS_BASE, sub)
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ps,
                                        0, winreg.KEY_READ):
                        keys.append(ps)
                except OSError:
                    pass
    except OSError:
        pass
    return keys


def audio_wake_get():
    """读「保持音频唤醒」状态（以第一个音频设备的 ConservationIdleTime 为准）。"""
    keys = _audio_powersettings_keys()
    if not keys:
        return {"ok": True, "state": None, "label": "未找到音频设备的 PowerSettings 键"}
    exists, _t, data = reg_read("HKLM\\%s" % keys[0], "ConservationIdleTime")
    if not exists:
        return {"ok": True, "state": None, "label": "未设置（驱动默认）"}
    try:
        raw = int(data)
    except (TypeError, ValueError):
        return {"ok": True, "state": None, "label": "异常值：%s" % data}
    if raw == 0:
        return {"ok": True, "state": True, "label": "已保持音频唤醒（禁用省电）"}
    return {"ok": True, "state": False, "label": "默认（允许音频设备休眠）"}


def audio_wake_set(on):
    """保持音频唤醒：on=True 把各音频设备 PowerSettings 三个值写 0（禁用省电）。

    多设备多值，备份/还原走独立的 audio_wake_backup.json（_gpu_switch_backup 只支持
    单键单值）。on=False 直接走 restore（还原备份，不写死默认值）。
    """
    if not on:
        return audio_wake_restore()
    keys = _audio_powersettings_keys()
    if not keys:
        return {"ok": False, "msg": "未找到音频设备的 PowerSettings 键，无法设置"}
    backup = {}
    for k in keys:
        for v in _AUDIO_WAKE_VALUES:
            exists, typ, data = reg_read("HKLM\\%s" % k, v)
            backup["%s|%s" % (k, v)] = {
                "existed": bool(exists),
                "type": typ if exists else None,
                "raw": _snap_value(data) if exists else None}
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(_AUDIO_WAKE_STATE, "w", encoding="utf-8") as f:
            json.dump(backup, f, ensure_ascii=False)
    except OSError as e:
        return {"ok": False, "msg": "备份原值失败：%s" % e}
    errs = []
    for k in keys:
        for v in _AUDIO_WAKE_VALUES:
            try:
                reg_write("HKLM\\%s" % k, v, "REG_DWORD", 0)
            except OSError as e:
                errs.append("%s\\%s：%s" % (k, v, e))
    after = audio_wake_get()
    if after.get("state") is not True:
        errs.append("回读复核未通过（期望已保持唤醒）")
    ok = not errs
    return {"ok": ok, "state": after.get("state"),
            "msg": "" if ok else "；".join(errs)}


def audio_wake_restore():
    """还原音频设备 PowerSettings 到上次写入前的值（读 audio_wake_backup.json）。"""
    if not os.path.isfile(_AUDIO_WAKE_STATE):
        return {"ok": False, "msg": "没有音频唤醒备份记录（可能从未修改过）。"}
    try:
        with open(_AUDIO_WAKE_STATE, "r", encoding="utf-8") as f:
            backup = json.load(f)
    except (OSError, ValueError) as e:
        return {"ok": False, "msg": "读取备份失败：%s" % e}
    errs = []
    for kv, rec in backup.items():
        if "|" not in kv:
            continue
        k, v = kv.split("|", 1)
        try:
            if rec.get("existed"):
                reg_write("HKLM\\%s" % k, v, "REG_DWORD", int(rec.get("raw")))
            else:
                reg_delete("HKLM\\%s" % k, v)
        except (OSError, ValueError, TypeError) as e:
            errs.append("%s\\%s：%s" % (k, v, e))
    ok = not errs
    if ok:
        try:
            os.remove(_AUDIO_WAKE_STATE)
        except OSError:
            pass
    return {"ok": ok, "state": audio_wake_get().get("state"),
            "msg": "" if ok else "；".join(errs)}


# ---- 2026-12-31 新增单项开关（通用单值 DWORD，复用 _gpu_switch_* 备份/回读/撤销）----
_WER_KEY = r"SOFTWARE\Microsoft\Windows\Windows Error Reporting"
_WER_VALUE = "Disabled"                 # 1=禁用错误报告
_DELOPT_KEY = r"SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization"
_DELOPT_VALUE = "DODownloadMode"        # 0=关闭传递优化
_THUMB_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"
_THUMB_VALUE = "DisableThumbnailCache"  # 1=禁用缩略图缓存
_FEEDS_KEY = r"SOFTWARE\Policies\Microsoft\Windows\Windows Feeds"
_FEEDS_VALUE = "EnableFeeds"            # 0=关闭资讯和兴趣
_MAINT_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Schedule\Maintenance"
_MAINT_VALUE = "MaintenanceDisabled"    # 1=关闭自动维护
_FBOOT_KEY = r"SYSTEM\CurrentControlSet\Control\Session Manager\Power"
_FBOOT_VALUE = "HiberbootEnabled"       # 0=关闭快速启动
_DUMP_KEY = r"SYSTEM\CurrentControlSet\Control\CrashControl"
_DUMP_VALUE = "CrashDumpEnabled"        # 0=关闭转储，>0=启用（1 完整/2 内核/3 小内存/7 自动）
_AUTODELAY_KEY = r"SYSTEM\CurrentControlSet\Control\Session Manager"
_AUTODELAY_VALUE = "AutoStartDelay"     # 默认 10（秒），0=立即启动（关闭启动延迟）
_LOCK_KEY = r"SOFTWARE\Policies\Microsoft\Windows\Personalization"
_LOCK_VALUE = "NoLockScreen"            # 1=禁用锁屏，不存在/0=默认启用锁屏


def _xtra_switch_get(hive, key, value, on_val, off_val, on_label, off_label):
    st = _gpu_switch_read(hive, key, value, on_val, off_val)
    if st["state"] is True:
        return {"ok": True, "state": True, "label": on_label}
    if st["state"] is False:
        return {"ok": True, "state": False, "label": off_label}
    if st["exists"]:
        return {"ok": True, "state": None, "label": "异常值：%s" % st["raw"]}
    return {"ok": True, "state": None, "label": "未设置（系统默认）"}


def _xtra_switch_set(name, hive, key, value, target, on_val, off_val):
    return _gpu_switch_set(name, hive, key, value, target, on_val, off_val)


def wer_get():
    return _xtra_switch_get("HKLM", _WER_KEY, _WER_VALUE, 1, 0,
                            "已关闭 Windows 错误报告", "默认（收集错误报告）")


def wer_set(on):
    if not on:
        return wer_restore()
    return _xtra_switch_set("WER", "HKLM", _WER_KEY, _WER_VALUE, 1, 1, 0)


def wer_restore():
    return _gpu_switch_restore("WER")


def delopt_get():
    return _xtra_switch_get("HKLM", _DELOPT_KEY, _DELOPT_VALUE, 0, 1,
                            "已关闭传递优化", "默认（参与 P2P 分发）")


def delopt_set(on):
    if not on:
        return delopt_restore()
    return _xtra_switch_set("DELOPT", "HKLM", _DELOPT_KEY, _DELOPT_VALUE, 0, 0, 1)


def delopt_restore():
    return _gpu_switch_restore("DELOPT")


def thumb_get():
    return _xtra_switch_get("HKCU", _THUMB_KEY, _THUMB_VALUE, 1, 0,
                            "已禁用缩略图缓存", "默认（生成缩略图缓存）")


def thumb_set(on):
    if not on:
        return thumb_restore()
    return _xtra_switch_set("THUMB", "HKCU", _THUMB_KEY, _THUMB_VALUE, 1, 1, 0)


def thumb_restore():
    return _gpu_switch_restore("THUMB")


def feeds_get():
    return _xtra_switch_get("HKLM", _FEEDS_KEY, _FEEDS_VALUE, 0, 1,
                            "已关闭资讯和兴趣", "默认（显示资讯）")


def feeds_set(on):
    if not on:
        return feeds_restore()
    return _xtra_switch_set("FEEDS", "HKLM", _FEEDS_KEY, _FEEDS_VALUE, 0, 0, 1)


def feeds_restore():
    return _gpu_switch_restore("FEEDS")


def maint_get():
    return _xtra_switch_get("HKLM", _MAINT_KEY, _MAINT_VALUE, 1, 0,
                            "已关闭自动维护", "默认（空闲自动维护）")


def maint_set(on):
    if not on:
        return maint_restore()
    return _xtra_switch_set("MAINT", "HKLM", _MAINT_KEY, _MAINT_VALUE, 1, 1, 0)


def maint_restore():
    return _gpu_switch_restore("MAINT")


def fastboot_get():
    return _xtra_switch_get("HKLM", _FBOOT_KEY, _FBOOT_VALUE, 0, 1,
                            "已关闭快速启动", "默认（启用快速启动）")


def fastboot_set(on):
    if not on:
        return fastboot_restore()
    return _xtra_switch_set("FBOOT", "HKLM", _FBOOT_KEY, _FBOOT_VALUE, 0, 0, 1)


def fastboot_restore():
    return _gpu_switch_restore("FBOOT")


def dump_get():
    """读蓝屏转储设置：0=已关闭，>0=启用（转储级别各异）。三态返回。"""
    exists, _t, data = reg_read("HKLM\\%s" % _DUMP_KEY, _DUMP_VALUE)
    if not exists:
        return {"ok": True, "state": None, "label": "未设置（默认启用转储）"}
    try:
        raw = int(data)
    except (TypeError, ValueError):
        return {"ok": True, "state": None, "label": "异常值：%s" % data}
    if raw == 0:
        return {"ok": True, "state": True, "label": "已关闭蓝屏转储"}
    lv = {1: "完整转储", 2: "内核转储", 3: "小内存转储", 7: "自动转储"}.get(raw)
    return {"ok": True, "state": False,
            "label": "已启用：%s（数值 %d）" % (lv or "转储", raw)}


def dump_set(on):
    if not on:
        return dump_restore()
    return _gpu_switch_set("DUMP", "HKLM", _DUMP_KEY, _DUMP_VALUE, 0, 0, -1)


def dump_restore():
    return _gpu_switch_restore("DUMP")


def autodelay_get():
    return _xtra_switch_get("HKLM", _AUTODELAY_KEY, _AUTODELAY_VALUE, 0, 10,
                            "已关闭启动延迟", "默认（延迟 10 秒）")


def autodelay_set(on):
    if not on:
        return autodelay_restore()
    return _xtra_switch_set("AUTODELAY", "HKLM", _AUTODELAY_KEY, _AUTODELAY_VALUE,
                            0, 0, 10)


def autodelay_restore():
    return _gpu_switch_restore("AUTODELAY")


def mpo_get():
    """读 MPO（多平面覆盖）状态：OverlayTestMode=5 表示已禁用（修黑屏/花屏），
    不存在或非 5 视为默认启用。三态返回（state=True=已关闭 MPO）。"""
    exists, _t, data = reg_read("HKLM\\%s" % _MPO_KEY, _MPO_VALUE)
    if not exists:
        return {"ok": True, "state": False, "label": "默认（MPO 启用）"}
    try:
        raw = int(data)
    except (TypeError, ValueError):
        return {"ok": True, "state": None, "label": "异常值：%s" % data}
    if raw == 5:
        return {"ok": True, "state": True, "label": "已关闭 MPO（修黑屏/花屏）"}
    return {"ok": True, "state": False,
            "label": "非标准值 %d（视为启用）" % raw}


def mpo_set(on):
    if not on:
        return mpo_restore()
    return _gpu_switch_set("MPO", "HKLM", _MPO_KEY, _MPO_VALUE, 5, 5, -1)


def mpo_restore():
    return _gpu_switch_restore("MPO")


def lockscreen_get():
    """读锁屏开关：NoLockScreen=1 表示已禁用锁屏，不存在/0 默认启用。"""
    exists, _t, data = reg_read("HKLM\\%s" % _LOCK_KEY, _LOCK_VALUE)
    if not exists:
        return {"ok": True, "state": False, "label": "默认（启用锁屏）"}
    try:
        raw = int(data)
    except (TypeError, ValueError):
        return {"ok": True, "state": None, "label": "异常值：%s" % data}
    if raw == 1:
        return {"ok": True, "state": True, "label": "已禁用锁屏"}
    return {"ok": True, "state": False, "label": "默认（启用锁屏）"}


def lockscreen_set(on):
    if not on:
        return lockscreen_restore()
    return _gpu_switch_set("LOCKSCREEN", "HKLM", _LOCK_KEY, _LOCK_VALUE, 1, 1, 0)


def lockscreen_restore():
    return _gpu_switch_restore("LOCKSCREEN")


def mpo_status():
    """只读检测 MPO（多平面覆盖）是否被禁用。"""
    exists, _t, data = reg_read("HKLM\\%s" % _MPO_KEY, _MPO_VALUE)
    if not exists:
        return {"ok": True, "enabled": True,
                "label": "MPO 默认启用（未做禁用测试）"}
    try:
        raw = int(data)
    except (TypeError, ValueError):
        return {"ok": True, "enabled": True,
                "label": "OverlayTestMode=%s（非标准值，视为启用）" % data}
    if raw == 5:
        return {"ok": True, "enabled": False,
                "label": "MPO 已被禁用（OverlayTestMode=5，常见于修复黑屏/花屏）"}
    return {"ok": True, "enabled": True, "label": "MPO 启用（OverlayTestMode=%d）" % raw}


def bypassio_status():
    """只读检测 BypassIO（DirectStorage 直通 IO）是否可用（Windows 11）。"""
    rc, out = run(["fsutil", "bypassio", "state", "C:"], timeout=30)
    if rc != 0:
        return {"ok": True, "supported": None,
                "label": "本机不支持查询 BypassIO（需 Windows 11 + 较新 fsutil）"}
    text = (out or "").strip()
    low = text.lower()
    if "not" in low and "supported" in low:
        return {"ok": True, "supported": False,
                "label": "BypassIO 不可用：%s" % text[:120]}
    if "supported" in low or "compatible" in low:
        return {"ok": True, "supported": True,
                "label": "BypassIO 可用（DirectStorage 直通 IO 生效）"}
    return {"ok": True, "supported": None, "label": "BypassIO 状态：%s" % text[:120]}


# ---- #10 CPU 软件缓解（Spectre/Meltdown）+ VBS/Hypervisor ----
_MIT_KEY = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management"
_MIT_VALUE = "FeatureSettingsOverride"
_MIT_MASK_VALUE = "FeatureSettingsOverrideMask"
_VBS_KEY = r"SYSTEM\CurrentControlSet\Control\DeviceGuard"
_VBS_VALUE = "EnableVirtualizationBasedSecurity"
_HVCI_KEY = r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity"
_HVCI_VALUE = "Enabled"


def mitigation_get():
    """读 CPU 软件缓解（Spectre/Meltdown）状态。

    FeatureSettingsOverride：0=关闭缓解（性能优先）、1=开启（安全默认）、
    键不存在=系统默认。返回 {ok, raw, enabled, label}。
    """
    exists, typ, data = reg_read("HKLM\\%s" % _MIT_KEY, _MIT_VALUE)
    if not exists:
        return {"ok": True, "raw": None, "enabled": None,
                "label": "未设置（系统默认开启缓解）"}
    try:
        raw = int(data)
    except (TypeError, ValueError):
        return {"ok": True, "raw": data, "enabled": None,
                "label": "异常值：%s" % data}
    return {"ok": True, "raw": raw,
            "enabled": (raw != 0),
            "label": ("已开启缓解（安全）" if raw != 0 else "已关闭缓解（性能优先）")}


def mitigation_set(enable):
    """开关 CPU 软件缓解。enable=True 开启（安全），False 关闭（性能）。

    写 FeatureSettingsOverride（0/1）+ FeatureSettingsOverrideMask（3），
    两个值都备份、写后回读复核。改后需重启生效。
    """
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    target = 1 if enable else 0
    # 多值备份：两个值都记，还原时一起还原（避免只备一个键的还原不完整坑）
    if not _gpu_switch_backup_multi("MITIGATION", [
            ("HKLM", _MIT_KEY, _MIT_VALUE),
            ("HKLM", _MIT_KEY, _MIT_MASK_VALUE)]):
        return {"ok": False, "msg": "备份原值失败，为安全起见未执行"}
    try:
        reg_write("HKLM\\%s" % _MIT_KEY, _MIT_VALUE, "REG_DWORD", target)
        reg_write("HKLM\\%s" % _MIT_KEY, _MIT_MASK_VALUE, "REG_DWORD", 3)
    except OSError as e:
        return {"ok": False, "msg": "写入注册表失败：%s" % e}
    exists, typ, data = reg_read("HKLM\\%s" % _MIT_KEY, _MIT_VALUE)
    if not exists or int(data) != target:
        return {"ok": False, "msg": "回读复核不一致：写了 %s 但读到 %s" % (target, data)}
    _record_switch_undo("MITIGATION")
    return {"ok": True, "enabled": bool(enable),
            "msg": "已%s CPU 软件缓解，需重启生效" % ("开启" if enable else "关闭")}


def mitigation_restore():
    """把 CPU 软件缓解还原为写入前的值（两个值都还原）。"""
    return _gpu_switch_restore("MITIGATION")


def _bcdedit_get_hv():
    """读 bcdedit 的 hypervisorlaunchtype（off/auto/...）。读不到返回 None。"""
    if shutil.which("bcdedit") is None:
        return None
    rc, out = run(["bcdedit", "/enum", "{current}"], timeout=15)
    if rc != 0 or not out:
        return None
    for line in out.splitlines():
        if "hypervisorlaunchtype" in line.lower():
            v = line.split()[-1].strip()
            return v if v else None
    return None


def vbs_available():
    """检测 VBS 功能是否可用：bcdedit 能否访问 BCD 存储。
    返回 (available: bool, reason: str)。bcdedit 缺失或读不到 BCD 时不可用。"""
    if shutil.which("bcdedit") is None:
        return False, "找不到 bcdedit.exe（系统启动配置工具缺失）"
    rc, out = run(["bcdedit", "/enum", "{current}"], timeout=15)
    if rc != 0:
        detail = ((out or "").strip().splitlines() or ["未知错误"])[0][:80]
        return False, "bcdedit 无法访问系统引导配置：%s" % detail
    return True, ""


def vbs_get():
    """读 VBS（基于虚拟化的安全性）综合状态。

    综合三处：bcdedit hypervisorlaunchtype、EnableVirtualizationBasedSecurity、
    HVCI(内存完整性) Enabled。enabled=True 在运行 / False 关闭 / None 无法判定。
    """
    res = {"ok": True, "hv": None, "vbs": None, "hvci": None,
           "enabled": None, "available": True, "avail_reason": "", "msg": ""}
    res["hv"] = _bcdedit_get_hv()
    # bcdedit 可用性：不可用时 UI 会置灰 VBS 开关并提示原因
    _avail, _reason = vbs_available()
    res["available"] = _avail
    res["avail_reason"] = _reason
    e, t, d = reg_read("HKLM\\%s" % _VBS_KEY, _VBS_VALUE)
    res["vbs"] = int(d) if e else None
    e2, t2, d2 = reg_read("HKLM\\%s" % _HVCI_KEY, _HVCI_VALUE)
    res["hvci"] = int(d2) if e2 else None
    hv = (res["hv"] or "").lower()
    if hv == "off" and res["vbs"] != 1 and res["hvci"] != 1:
        res["enabled"] = False
    elif hv not in ("", "off") or res["vbs"] == 1 or res["hvci"] == 1:
        res["enabled"] = True
    return res


def vbs_set(off):
    """关闭/开启 VBS。off=True 关闭（性能），False 开启（安全）。

    涉及 bcdedit hypervisorlaunchtype + DeviceGuard 注册表 + HVCI，均需管理员，
    改后需重启。写前备份（注册表值），bcdedit 原值单独记在备份 JSON 的 extra 字段。
    """
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（请以管理员身份重新运行本程序）"}
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    hv_now = _bcdedit_get_hv()
    if not _gpu_switch_backup("VBS", "HKLM", _VBS_KEY, _VBS_VALUE):
        return {"ok": False, "msg": "备份原值失败，为安全起见未执行"}
    # 把 HVCI 和 bcdedit 原值也记进同一份备份
    allrec = _gpu_switch_load()
    rec = allrec.get("VBS") or {}
    e2, t2, d2 = reg_read("HKLM\\%s" % _HVCI_KEY, _HVCI_VALUE)
    rec["extra"] = {"hvci_existed": bool(e2),
                    "hvci_raw": _snap_value(d2) if e2 else None,
                    "hv": hv_now}
    allrec["VBS"] = rec
    if not _gpu_switch_save(allrec):
        return {"ok": False, "msg": "备份原值失败，为安全起见未执行"}
    # 1) bcdedit —— 硬前提：失败/缺失就中止，绝不只改注册表留一半状态
    hv_target = "off" if off else ("auto" if not hv_now else hv_now)
    if not shutil.which("bcdedit"):
        return {"ok": False, "enabled": not off,
                "msg": "找不到 bcdedit.exe（系统启动配置工具缺失），已中止，未做任何改动"}
    rc, o = run(["bcdedit", "/set", "hypervisorlaunchtype", hv_target], timeout=30)
    if rc != 0:
        detail = (o or "").strip()[:120] or "无输出"
        return {"ok": False, "enabled": not off,
                "msg": "bcdedit 失败：%s。已中止，未改动 VBS 注册表。\n\n"
                       "这通常是系统引导配置（BCD/EFI 分区）异常导致，本工具无法绕过；"
                       "常见于迁移/克隆过系统或装过双系统的机器。"
                       % detail}
    errs = []
    # 2) EnableVirtualizationBasedSecurity
    try:
        reg_write("HKLM\\%s" % _VBS_KEY, _VBS_VALUE, "REG_DWORD", 0 if off else 1)
    except OSError as e:
        errs.append("写 VBS 注册表失败：%s" % e)
    # 3) HVCI（内存完整性）
    try:
        reg_write("HKLM\\%s" % _HVCI_KEY, _HVCI_VALUE, "REG_DWORD", 0 if off else 1)
    except OSError as e:
        errs.append("写 HVCI 注册表失败：%s" % e)
    # 回读复核（注册表部分）
    e, t, d = reg_read("HKLM\\%s" % _VBS_KEY, _VBS_VALUE)
    if e and int(d) != (0 if off else 1):
        errs.append("回读复核不一致：VBS 注册表期望 %s 实际 %s"
                    % (0 if off else 1, d))
    ok = not errs
    msg = "；".join(errs) if errs else ("已%s VBS，需重启生效" % ("关闭" if off else "开启"))
    return {"ok": ok, "enabled": not off, "msg": msg}


def vbs_restore():
    """把 VBS 还原为写入前的值（含 bcdedit 与 HVCI）。"""
    allrec = _gpu_switch_load()
    rec = allrec.get("VBS")
    if not rec:
        return {"ok": False, "msg": "没有 VBS 的备份记录，无需还原"}
    errs = []
    extra = rec.get("extra") or {}
    # 1) bcdedit 还原
    if extra.get("hv") is not None and shutil.which("bcdedit"):
        rc, o = run(["bcdedit", "/set", "hypervisorlaunchtype",
                     extra["hv"]], timeout=30)
        if rc != 0:
            errs.append("bcdedit 还原失败：%s" % ((o or "").strip()[:120] or "无输出"))
    # 2) VBS 注册表还原
    try:
        if rec.get("existed"):
            reg_write("HKLM\\%s" % _VBS_KEY, _VBS_VALUE, "REG_DWORD",
                      int(rec.get("raw")))
        else:
            reg_delete("HKLM\\%s" % _VBS_KEY, _VBS_VALUE)
    except (OSError, ValueError, TypeError) as e:
        errs.append("VBS 注册表还原失败：%s" % e)
    # 3) HVCI 还原
    try:
        if extra.get("hvci_existed"):
            reg_write("HKLM\\%s" % _HVCI_KEY, _HVCI_VALUE, "REG_DWORD",
                      int(extra.get("hvci_raw")))
        else:
            reg_delete("HKLM\\%s" % _HVCI_KEY, _HVCI_VALUE)
    except (OSError, ValueError, TypeError) as e:
        errs.append("HVCI 还原失败：%s" % e)
    ok = not errs
    if ok:
        allrec.pop("VBS", None)
        _gpu_switch_save(allrec)
    return {"ok": ok, "msg": "" if ok else "；".join(errs)}


# ---- #11 高性能 GPU 偏好（UserGpuPreferences）----
_GPU_PREF_KEY = r"Software\Microsoft\DirectX\UserGpuPreferences"
_GPU_PREF_LABELS = {2: "高性能（独立显卡）", 1: "节能（集成显卡）",
                    0: "自动（让 Windows 决定）"}


def gpu_pref_list():
    """列出已设 GPU 偏好的 exe。返回 [{exe, pref, label}]。"""
    out = []
    for nm, _t, data in _reg_values("HKCU", _GPU_PREF_KEY, cap=500):
        pref = None
        if isinstance(data, str):
            m = re.search(r"GpuPreference=(\d+)", data)
            if m:
                pref = int(m.group(1))
        out.append({"exe": nm, "pref": pref,
                    "label": _GPU_PREF_LABELS.get(pref, "自定义（%s）" % data)})
    return out


def gpu_pref_set(exe_path, pref):
    """设某 exe 的 GPU 偏好（2=高性能 1=节能 0=自动）。写前备份、写后回读复核。"""
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    try:
        pref = int(pref)
    except (TypeError, ValueError):
        return {"ok": False, "msg": "偏好值非法"}
    if pref not in (0, 1, 2):
        return {"ok": False, "msg": "偏好值必须是 0 / 1 / 2"}
    if not _gpu_switch_backup("GPUPREF:%s" % exe_path, "HKCU", _GPU_PREF_KEY, exe_path):
        return {"ok": False, "msg": "备份原值失败，为安全起见未执行"}
    try:
        reg_write("HKCU\\%s" % _GPU_PREF_KEY, exe_path, "REG_SZ",
                  "GpuPreference=%d;" % pref)
    except OSError as e:
        return {"ok": False, "msg": "写入注册表失败：%s" % e}
    exists, typ, data = reg_read("HKCU\\%s" % _GPU_PREF_KEY, exe_path)
    if not exists or ("GpuPreference=%d;" % pref) not in str(data):
        return {"ok": False, "msg": "回读复核不一致：读到 %s" % data}
    return {"ok": True, "pref": pref, "label": _GPU_PREF_LABELS.get(pref, ""),
            "msg": "已设置 %s → %s" % (exe_path, _GPU_PREF_LABELS.get(pref, ""))}


def gpu_pref_remove(exe_path):
    """移除某 exe 的 GPU 偏好（写前备份、可撤销）。"""
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    if not _gpu_switch_backup("GPUPREF:%s" % exe_path, "HKCU", _GPU_PREF_KEY, exe_path):
        return {"ok": False, "msg": "备份原值失败，为安全起见未执行"}
    try:
        reg_delete("HKCU\\%s" % _GPU_PREF_KEY, exe_path)
    except OSError as e:
        return {"ok": False, "msg": "删除失败：%s" % e}
    return {"ok": True, "msg": "已移除 %s 的 GPU 偏好" % exe_path}


def rebar_status():
    """检测 Resizable BAR（ReBAR / AMD SAM）是否开启。

    NVIDIA 卡用 `nvidia-smi -q` 查 BAR1 内存总量：接近显存大小 = 已开启；
    只有几十~几百 MiB = 未开启（BIOS 里没开 Above 4G Decoding / Re-Size BAR）。
    非 NVIDIA 卡或无 nvidia-smi 返回 state=None（无法检测）。
    """
    if shutil.which("nvidia-smi") is None:
        return {"ok": True, "state": None, "bar1_mb": None,
                "label": "无法检测（未找到 NVIDIA 显卡 / nvidia-smi）"}
    rc, out = run(["nvidia-smi", "-q"], timeout=20)
    if rc != 0 or not out:
        return {"ok": True, "state": None, "bar1_mb": None,
                "label": "无法检测（nvidia-smi 查询失败）"}
    bar1 = None
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if "BAR1 Memory Usage" in line:
            for j in range(i + 1, min(i + 6, len(lines))):
                if "Total" in lines[j]:
                    m = re.search(r"(\d+)\s*MiB", lines[j])
                    if m:
                        bar1 = int(m.group(1))
                    break
            break
    if bar1 is None:
        return {"ok": True, "state": None, "bar1_mb": None,
                "label": "读不到 BAR1 信息（驱动可能过旧）"}
    enabled = bar1 >= 1024      # BAR1 > 1GB 视为开启
    return {"ok": True, "state": enabled, "bar1_mb": bar1,
            "label": ("Resizable BAR 已开启（BAR1 %d MiB）" % bar1 if enabled
                      else "Resizable BAR 未开启（BAR1 仅 %d MiB，需去 BIOS 开启 "
                           "Above 4G Decoding + Re-Size BAR Support）" % bar1)}


def vrr_status():
    """检测显示器 VRR（可变刷新率 / FreeSync / G-SYNC）支持。

    用 `dxdiag /t` 导出报告，解析「Variable Refresh Rate Support / 可变刷新率」
    字段。只读检测，不修改任何设置。
    """
    if shutil.which("dxdiag") is None:
        return {"ok": True, "state": None,
                "label": "无法检测（找不到 dxdiag）"}
    tmp = os.path.join(tempfile.gettempdir(), "wtb_dxdiag_%d.txt" % os.getpid())
    try:
        rc, _ = run(["dxdiag", "/t", tmp], timeout=40)
        if rc != 0 or not os.path.isfile(tmp):
            return {"ok": True, "state": None, "label": "无法检测（dxdiag 导出失败）"}
        try:
            txt = open(tmp, "r", encoding="utf-8", errors="replace").read()
        except OSError:
            return {"ok": True, "state": None, "label": "无法检测（读报告失败）"}
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    vrr = None
    for line in txt.splitlines():
        if "Variable Refresh Rate Support" in line or "可变刷新率" in line:
            low = line.lower()
            if "yes" in low or "已启用" in line or "启用" in line or "是" in line:
                vrr = True
            elif "no" in low or "未" in line or "否" in line:
                vrr = False
            break
    if vrr is None:
        return {"ok": True, "state": None,
                "label": "报告里未读到 VRR 字段（驱动 / 显示器可能不支持）"}
    return {"ok": True, "state": vrr,
            "label": ("显示器 VRR：已支持（FreeSync / G-SYNC 可用）" if vrr
                      else "显示器 VRR：未支持（可去显示器 OSD / 显卡控制面板开启 "
                           "FreeSync / G-SYNC）")}


# ---- #13 低延迟音频（MMCSS）----
_MMCSS_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile"
_MMCSS_AUDIO_KEY = _MMCSS_KEY + r"\Tasks\Audio"


def mmcss_status():
    """读 MMCSS 低延迟音频状态（SystemResponsiveness=0 表示已调低延迟）。"""
    e1, t1, d1 = reg_read("HKLM\\%s" % _MMCSS_KEY, "SystemResponsiveness")
    e2, t2, d2 = reg_read("HKLM\\%s" % _MMCSS_AUDIO_KEY, "Scheduling Category")
    sysresp = int(d1) if e1 else None
    sched = (str(d2) if e2 else None)
    enabled = (sysresp == 0)
    return {"ok": True, "sysresp": sysresp, "sched": sched, "enabled": enabled,
            "label": ("MMCSS 已调低延迟（SystemResponsiveness=0）" if enabled
                      else "MMCSS 默认（未调低延迟）")}


def mmcss_set(enable):
    """开关 MMCSS 低延迟音频。写 SystemResponsiveness=0 + Tasks 音频高优先级。

    写前备份全部 3 个键值对、写后回读复核。改后需重启音频应用（或注销）生效。
    """
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    # 多值备份：3 个键值对一起备（含 type，Scheduling Category 是 REG_SZ 不是 DWORD）
    if not _gpu_switch_backup_multi("MMCSS", [
            ("HKLM", _MMCSS_KEY, "SystemResponsiveness"),
            ("HKLM", _MMCSS_KEY, "NetworkThrottlingIndex"),
            ("HKLM", _MMCSS_AUDIO_KEY, "Scheduling Category")]):
        return {"ok": False, "msg": "备份原值失败，为安全起见未执行"}
    try:
        reg_write("HKLM\\%s" % _MMCSS_KEY, "SystemResponsiveness", "REG_DWORD",
                  0 if enable else 20)
        reg_write("HKLM\\%s" % _MMCSS_KEY, "NetworkThrottlingIndex", "REG_DWORD",
                  0xFFFFFFFF if enable else 10)
        # Tasks\Audio 优先级：低延迟时用 High
        reg_write("HKLM\\%s" % _MMCSS_AUDIO_KEY, "Scheduling Category", "REG_SZ",
                  "High" if enable else "Medium")
    except OSError as e:
        return {"ok": False, "msg": "写入注册表失败：%s" % e}
    exists, typ, data = reg_read("HKLM\\%s" % _MMCSS_KEY, "SystemResponsiveness")
    if not exists or int(data) != (0 if enable else 20):
        return {"ok": False, "msg": "回读复核不一致：读到 %s" % data}
    _record_switch_undo("MMCSS")
    return {"ok": True, "enabled": bool(enable),
            "msg": "已%s MMCSS 低延迟音频" % ("开启" if enable else "关闭")}


def mmcss_restore():
    """把 MMCSS 低延迟音频还原为写入前的值（3 个键值对都还原）。"""
    return _gpu_switch_restore("MMCSS")


# ---- 游戏模式（一键预设，编排多个性能开关）----
_GAME_MODE_STATE = os.path.join(DATA, "game_mode_state.json")


def _game_mode_steps():
    """游戏模式编排的开关清单：(名称, 进入函数, 退出函数)。

    每个开关的 set 会自动备份「进入前」原值、restore 会还原到进入前，
    所以游戏模式本身不需要再额外快照各值 —— 只需记住「哪些项进入成功了」，
    退出时只还原那些成功过的项。
    """
    return [
        ("处理器加速模式（激进）", lambda: cpu_boost_set(2, 2), cpu_boost_restore),
        ("前台时间片（游戏推荐）", lambda: timeslice_set(38), timeslice_restore),
        ("核心停泊（完全不停泊）", lambda: core_parking_set(100, 100),
         core_parking_restore),
        ("禁用 CPU 空闲（C-State）", lambda: cpu_idle_set(True), cpu_idle_restore),
        ("硬件加速 GPU 调度", lambda: gpu_hags_set(True), gpu_hags_restore),
        ("MMCSS 低延迟音频", lambda: mmcss_set(True), mmcss_restore),
        ("保持唤醒（防睡眠）", lambda: sleep_timeout_set(0, 0), sleep_timeout_restore),
        ("计时器精度（1ms）", lambda: timer_resolution_set(True),
         lambda: timer_resolution_set(False)),
    ]


def game_mode_status():
    """读当前是否处于游戏模式。"""
    if os.path.isfile(_GAME_MODE_STATE):
        try:
            with open(_GAME_MODE_STATE, "r", encoding="utf-8") as f:
                st = json.load(f)
            return {"active": True, "since": st.get("since"),
                    "results": st.get("results") or []}
        except (OSError, ValueError):
            pass
    return {"active": False, "since": None, "results": []}


def game_mode_enter(selected=None):
    """进入游戏模式：应用一组高性能设置。逐项执行，失败不阻断其余项。

    selected 是要执行的项名列表（对应 _game_mode_steps 的 name），None = 全部。
    """
    if game_mode_status().get("active"):
        return {"ok": False, "active": True,
                "msg": "已在游戏模式中，请先退出再重新进入"}
    steps = _game_mode_steps()
    if selected is not None:
        sel = set(selected)
        steps = [s for s in steps if s[0] in sel]
    if not steps:
        return {"ok": False, "active": False,
                "msg": "没有勾选任何项，未执行"}
    results = []
    for name, enter_fn, _exit_fn in steps:
        try:
            r = enter_fn() or {}
            results.append({"name": name, "ok": bool(r.get("ok")),
                            "msg": r.get("msg") or ""})
        except Exception as e:
            results.append({"name": name, "ok": False, "msg": str(e)})
    st = {"since": time.strftime("%Y-%m-%d %H:%M:%S"), "results": results}
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(_GAME_MODE_STATE, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
    except OSError:
        pass                        # 状态保存失败不阻断（各开关已生效）
    ok_cnt = sum(1 for r in results if r["ok"])
    if ok_cnt == len(results):
        msg = "已进入游戏模式（全部 %d 项生效）" % len(results)
    else:
        msg = "游戏模式部分生效（%d/%d 项，失败项见结果）" % (ok_cnt, len(results))
    return {"ok": ok_cnt == len(results), "active": True, "results": results,
            "msg": msg}


def game_mode_exit():
    """一键退出游戏模式：只还原「进入时成功」的开关到进入前的值。"""
    st = game_mode_status()
    if not st.get("active"):
        return {"ok": False, "active": False, "msg": "当前不在游戏模式中"}
    entered = {r.get("name"): bool(r.get("ok")) for r in (st.get("results") or [])}
    results = []
    for name, _enter_fn, exit_fn in _game_mode_steps():
        if not entered.get(name):
            continue                # 进入时失败的项，退出时跳过（它本就没被改）
        try:
            r = exit_fn() or {}
            results.append({"name": name, "ok": bool(r.get("ok")),
                            "msg": r.get("msg") or ""})
        except Exception as e:
            results.append({"name": name, "ok": False, "msg": str(e)})
    ok_cnt = sum(1 for r in results if r["ok"])
    if ok_cnt == len(results):
        try:
            os.remove(_GAME_MODE_STATE)
        except OSError:
            pass
    else:
        # 部分还原失败：保留状态文件，只留「进入成功但本次还原失败」的项，
        # 下次退出时只重试这些，避免重复还原已成功的项。
        failed = {r["name"] for r in results if not r["ok"]}
        remain = [r for r in (st.get("results") or [])
                  if r.get("name") in failed and r.get("ok")]
        try:
            os.makedirs(DATA, exist_ok=True)
            with open(_GAME_MODE_STATE, "w", encoding="utf-8") as f:
                json.dump({"since": st.get("since"), "results": remain},
                          f, ensure_ascii=False)
        except OSError:
            pass
    if ok_cnt == len(results):
        msg = "已退出游戏模式（全部 %d 项还原）" % len(results)
    else:
        msg = "退出游戏模式（%d/%d 项还原，失败项见结果）" % (ok_cnt, len(results))
    return {"ok": ok_cnt == len(results), "active": False, "results": results,
            "msg": msg}


# ---- 网络 QoS（Nagle 禁用 + QoS 保留带宽释放）----
_TCPIP_INTERFACES = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces"
_PSCHED_KEY = r"SOFTWARE\Policies\Microsoft\Windows\Psched"
_PSCHED_VALUE = "NonBestEffortLimit"       # 0=释放全部带宽（不留 20% 给 QoS）
_QOS_NAGLE_STATE = os.path.join(DATA, "qos_nagle_backup.json")


def _active_iface_guids():
    """枚举活动网卡 GUID：Interfaces 下带非回环 IPv4 地址的子键。"""
    if winreg is None:
        return []
    guids = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _TCPIP_INTERFACES,
                            0, winreg.KEY_READ) as k:
            i = 0
            while True:
                try:
                    guid = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                ips = []
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                        "%s\\%s" % (_TCPIP_INTERFACES, guid),
                                        0, winreg.KEY_READ) as ik:
                        for vname in ("IPAddress", "DhcpIPAddress"):
                            try:
                                val, _ = winreg.QueryValueEx(ik, vname)
                            except OSError:
                                continue
                            if isinstance(val, (list, tuple)):
                                ips += [str(x) for x in val]
                            elif val:
                                ips.append(str(val))
                except OSError:
                    continue
                if any(x and x != "0.0.0.0" and not x.startswith("127.")
                       for x in ips):
                    guids.append(guid)
    except OSError:
        pass
    return guids


def qos_nagle_get():
    """读 Nagle 禁用状态。True=已禁用（所有活动网卡 TcpAckFrequency=1 且 TCPNoDelay=1）。"""
    guids = _active_iface_guids()
    if not guids:
        return {"ok": True, "state": None, "label": "未找到活动网卡"}
    for guid in guids:
        base = "HKLM\\%s\\%s" % (_TCPIP_INTERFACES, guid)
        e1, _t1, d1 = reg_read(base, "TcpAckFrequency")
        e2, _t2, d2 = reg_read(base, "TCPNoDelay")
        if not (e1 and e2 and int(d1) == 1 and int(d2) == 1):
            return {"ok": True, "state": False, "label": "默认（Nagle 算法开启）"}
    return {"ok": True, "state": True, "label": "已禁用 Nagle（低延迟）"}


def qos_nagle_set(on):
    """禁用/恢复 Nagle 算法。on=True 对每个活动网卡写 TcpAckFrequency=1 + TCPNoDelay=1；
    on=False 删掉这两个值（恢复系统默认）。多网卡多值，独立备份。"""
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    guids = _active_iface_guids()
    if not guids:
        return {"ok": False, "msg": "未找到活动网卡，无法设置"}
    backup = {}
    for guid in guids:
        base = "HKLM\\%s\\%s" % (_TCPIP_INTERFACES, guid)
        for v in ("TcpAckFrequency", "TCPNoDelay"):
            exists, typ, data = reg_read(base, v)
            backup["%s|%s" % (guid, v)] = {
                "guid": guid, "value": v,
                "existed": bool(exists),
                "type": typ if exists else None,
                "raw": _snap_value(data) if exists else None}
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(_QOS_NAGLE_STATE, "w", encoding="utf-8") as f:
            json.dump(backup, f, ensure_ascii=False)
    except OSError as e:
        return {"ok": False, "msg": "备份原值失败：%s" % e}
    errs = []
    for guid in guids:
        base = "HKLM\\%s\\%s" % (_TCPIP_INTERFACES, guid)
        try:
            if on:
                reg_write(base, "TcpAckFrequency", "REG_DWORD", 1)
                reg_write(base, "TCPNoDelay", "REG_DWORD", 1)
            else:
                reg_delete(base, "TcpAckFrequency")
                reg_delete(base, "TCPNoDelay")
        except OSError as e:
            errs.append("%s：%s" % (guid, e))
    after = qos_nagle_get()
    if on and after.get("state") is not True:
        errs.append("回读复核未通过（期望已禁用 Nagle）")
    if not on and after.get("state") is not False:
        errs.append("回读复核未通过（期望已恢复默认）")
    ok = not errs
    return {"ok": ok, "state": after.get("state"),
            "msg": "" if ok else "；".join(errs)}


def qos_nagle_restore():
    """还原 Nagle 到写入前的值（读 qos_nagle_backup.json）。"""
    if not os.path.isfile(_QOS_NAGLE_STATE):
        return {"ok": False, "msg": "没有 Nagle 备份记录（可能从未修改过）。"}
    try:
        with open(_QOS_NAGLE_STATE, "r", encoding="utf-8") as f:
            backup = json.load(f)
    except (OSError, ValueError) as e:
        return {"ok": False, "msg": "读取备份失败：%s" % e}
    errs = []
    for rec in backup.values():
        guid, value = rec.get("guid"), rec.get("value")
        base = "HKLM\\%s\\%s" % (_TCPIP_INTERFACES, guid)
        try:
            if rec.get("existed"):
                reg_write(base, value, rec.get("type") or "REG_DWORD",
                          _snap_value(rec.get("raw")))
            else:
                reg_delete(base, value)
        except (OSError, ValueError, TypeError) as e:
            errs.append("%s\\%s：%s" % (guid, value, e))
    ok = not errs
    if ok:
        try:
            os.remove(_QOS_NAGLE_STATE)
        except OSError:
            pass
    return {"ok": ok, "msg": "" if ok else "；".join(errs)}


def qos_bandwidth_get():
    """读 QoS 保留带宽状态。True=已释放（NonBestEffortLimit=0），False=默认。"""
    exists, _t, data = reg_read("HKLM\\%s" % _PSCHED_KEY, _PSCHED_VALUE)
    if exists and int(data) == 0:
        return {"ok": True, "state": True, "label": "已释放 QoS 保留带宽"}
    return {"ok": True, "state": False, "label": "默认（保留 20% 带宽给 QoS）"}


def qos_bandwidth_set(release):
    """释放/恢复 QoS 保留带宽。release=True 写 NonBestEffortLimit=0；False 删键恢复默认。"""
    if winreg is None:
        return {"ok": False, "msg": "当前环境无法访问注册表"}
    if not _gpu_switch_backup("QOS_PSCHED", "HKLM", _PSCHED_KEY, _PSCHED_VALUE):
        return {"ok": False, "msg": "备份原值失败，为安全起见未执行"}
    try:
        if release:
            reg_write("HKLM\\%s" % _PSCHED_KEY, _PSCHED_VALUE, "REG_DWORD", 0)
        else:
            reg_delete("HKLM\\%s" % _PSCHED_KEY, _PSCHED_VALUE)
    except OSError as e:
        return {"ok": False, "msg": "写入失败：%s" % e}
    exists, _t, data = reg_read("HKLM\\%s" % _PSCHED_KEY, _PSCHED_VALUE)
    if release and (not exists or int(data) != 0):
        return {"ok": False, "msg": "回读复核不一致：读到 %s" % data}
    if not release and exists:
        return {"ok": False, "msg": "回读复核不一致：键仍存在"}
    return {"ok": True, "state": release,
            "msg": "已%s QoS 保留带宽" % ("释放" if release else "恢复默认")}


def qos_bandwidth_restore():
    """把 QoS 保留带宽还原为写入前的值。"""
    return _gpu_switch_restore("QOS_PSCHED")


# ---- TCP 自动调优（netsh autotuninglevel）----
_TCP_AUTOTUNING_STATE = os.path.join(DATA, "tcp_autotuning_backup.json")
_TCP_AUTOTUNING_LABELS = {
    "normal": "默认（自动调优开）",
    "disabled": "已禁用（低延迟，可能降低下载速度）",
    "restricted": "受限（折中）",
    "highlyrestricted": "高度受限",
    "experimental": "实验性",
}


def tcp_autotuning_get():
    """读 TCP 接收窗口自动调优级别（netsh int tcp show global）。"""
    rc, out = run(["netsh", "int", "tcp", "show", "global"], timeout=15)
    if rc != 0 or not out:
        return {"ok": False, "level": None, "label": "无法读取（netsh 失败）"}
    for line in (out or "").splitlines():
        if "自动调节级别" in line or "Auto-Tuning Level" in line:
            v = line.split(":")[-1].strip().lower()
            return {"ok": True, "level": v,
                    "label": _TCP_AUTOTUNING_LABELS.get(v, v)}
    return {"ok": False, "level": None, "label": "未读到自动调节级别"}


def tcp_autotuning_set(level):
    """设置 TCP 自动调优级别（normal/disabled/restricted）。写前备份、写后回读复核。"""
    level = (level or "").lower()
    if level not in _TCP_AUTOTUNING_LABELS:
        return {"ok": False, "msg": "未知的调优级别：%s" % level}
    before = tcp_autotuning_get()
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(_TCP_AUTOTUNING_STATE, "w", encoding="utf-8") as f:
            json.dump({"level": before.get("level"), "ts": time.time()},
                      f, ensure_ascii=False)
    except OSError as e:
        return {"ok": False, "msg": "备份原值失败：%s" % e}
    rc, out = run(["netsh", "int", "tcp", "set", "global",
                   "autotuninglevel=%s" % level], timeout=15)
    if rc != 0:
        return {"ok": False, "msg": "设置失败：%s" % ((out or "").strip()[:120] or "无输出")}
    after = tcp_autotuning_get()
    if after.get("level") != level:
        return {"ok": False, "msg": "回读复核不一致：期望 %s 实际 %s"
                % (level, after.get("level"))}
    try:
        from services.history import record_undo
        record_undo("TCP 自动调优", "netsh", {"kind": "tcp_autotuning"},
                    source="网络设置", detail="还原到本次修改前的值")
    except Exception:
        pass
    return {"ok": True, "level": level, "label": _TCP_AUTOTUNING_LABELS.get(level, level),
            "msg": "已设为 %s" % _TCP_AUTOTUNING_LABELS.get(level, level)}


def tcp_autotuning_restore():
    """把 TCP 自动调优还原为写入前的值。"""
    if not os.path.isfile(_TCP_AUTOTUNING_STATE):
        return {"ok": False, "msg": "没有 TCP 自动调优备份记录（可能从未修改过）。"}
    try:
        with open(_TCP_AUTOTUNING_STATE, "r", encoding="utf-8") as f:
            rec = json.load(f)
        old = rec.get("level")
    except (OSError, ValueError) as e:
        return {"ok": False, "msg": "读取备份失败：%s" % e}
    if not old or old not in _TCP_AUTOTUNING_LABELS:
        return {"ok": False, "msg": "备份记录无有效原值"}
    rc, out = run(["netsh", "int", "tcp", "set", "global",
                   "autotuninglevel=%s" % old], timeout=15)
    if rc != 0:
        return {"ok": False, "msg": "还原失败：%s" % ((out or "").strip()[:120] or "无输出")}
    try:
        os.remove(_TCP_AUTOTUNING_STATE)
    except OSError:
        pass
    return {"ok": True, "level": old, "msg": "已还原为 %s"
            % _TCP_AUTOTUNING_LABELS.get(old, old)}


# ---- 切换 DNS（netsh interface ip set dns）----
_DNS_STATE = os.path.join(DATA, "dns_backup.json")
_DNS_PRESETS = [
    ("cloudflare", "Cloudflare", "1.1.1.1", "1.0.0.1"),
    ("google", "Google", "8.8.8.8", "8.8.4.4"),
    ("ali", "阿里", "223.5.5.5", "223.6.6.6"),
    ("dnspod", "腾讯 DNSPod", "119.29.29.29", "119.28.28.28"),
]
_VIRTUAL_NIC_HINTS = ("radmin", "vmware", "virtualbox", "loopback", "vpn",
                     "hyper-v", "vethernet", "tap", "tunnel", "virtual")


def dns_adapters():
    """枚举「已连接」的物理网卡接口名（排除 VPN/虚拟机等虚拟网卡）。"""
    rc, out = run(["netsh", "interface", "show", "interface"], timeout=15)
    if rc != 0 or not out:
        return []
    adapters = []
    for line in (out or "").splitlines():
        if "已连接" not in line:
            continue
        if "接口名称" in line or "----" in line:
            continue
        m = re.search(r"已启用\s+已连接\s+\S+\s+(.+)$", line)
        if not m:
            continue
        name = m.group(1).strip()
        if not name:
            continue
        low = name.lower()
        if any(h in low for h in _VIRTUAL_NIC_HINTS):
            continue
        adapters.append(name)
    return adapters


def dns_get(adapter):
    """读某网卡当前 DNS。返回 {ok, dhcp, dns}，dhcp=True=自动获取。"""
    rc, out = run(["netsh", "interface", "ip", "show", "dnsservers", adapter],
                  timeout=15)
    if rc != 0 or not out:
        return {"ok": False, "dhcp": None, "dns": [], "label": "无法读取"}
    dhcp = None
    dns = []
    for line in out.splitlines():
        if "DNS 服务器" not in line and "dnsservers" not in line.lower():
            continue
        if ":" not in line:
            continue
        val = line.split(":", 1)[-1].strip()
        if val:
            dns.append(val)
        if "DHCP" in line:
            dhcp = True
        elif "静态" in line or "statically" in line.lower():
            dhcp = False
    label = ("自动获取（%s）" % dns[0]) if (dhcp and dns) else \
            ("手动（%s）" % ", ".join(dns)) if dns else "未读到 DNS"
    return {"ok": True, "dhcp": dhcp, "dns": dns, "label": label}


def _dns_backup_load():
    if os.path.isfile(_DNS_STATE):
        try:
            with open(_DNS_STATE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    return {}


def _dns_backup_save(rec):
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(_DNS_STATE, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        return True
    except OSError:
        return False


def dns_set(adapter, preset_key):
    """把某网卡 DNS 设为预设（Cloudflare/Google/阿里/DNSPod）。写前备份、回读复核。"""
    preset = next((p for p in _DNS_PRESETS if p[0] == preset_key), None)
    if preset is None:
        return {"ok": False, "msg": "未知的 DNS 预设：%s" % preset_key}
    _, pname, dns1, dns2 = preset
    before = dns_get(adapter)
    if not before.get("ok"):
        return {"ok": False, "msg": "读取当前 DNS 失败，无法备份"}
    rec = _dns_backup_load()
    rec[adapter] = {"dhcp": before.get("dhcp"), "dns": before.get("dns")}
    if not _dns_backup_save(rec):
        return {"ok": False, "msg": "备份原值失败，为安全起见未执行"}
    rc, out = run(["netsh", "interface", "ip", "set", "dns", adapter,
                   "static", dns1], timeout=20)
    if rc != 0:
        return {"ok": False, "msg": "设置失败：%s"
                % ((out or "").strip()[:120] or "无输出")}
    # 第二个 DNS（index=2 失败不致命，主 DNS 已生效）
    run(["netsh", "interface", "ip", "add", "dns", adapter, dns2, "index=2"],
        timeout=20)
    run(["ipconfig", "/flushdns"], timeout=20)     # 切 DNS 后清缓存立即生效
    after = dns_get(adapter)
    if dns1 not in after.get("dns", []):
        return {"ok": False, "msg": "回读复核不一致：期望 %s 实际 %s"
                % (dns1, after.get("dns"))}
    try:
        from services.history import record_undo
        record_undo("DNS（%s）" % adapter, "netsh", {"kind": "dns", "adapter": adapter},
                    source="网络设置", detail="还原到本次修改前的值")
    except Exception:
        pass
    return {"ok": True, "dns": after.get("dns"), "label": pname,
            "msg": "已切换到 %s（%s / %s）" % (pname, dns1, dns2)}


def dns_restore(adapter):
    """把某网卡 DNS 还原为切换前的值（自动获取或原静态 DNS）。"""
    rec = _dns_backup_load().get(adapter)
    if not rec:
        return {"ok": False, "msg": "没有该网卡的 DNS 备份记录（可能从未修改过）。"}
    errs = []
    if rec.get("dhcp"):
        rc, out = run(["netsh", "interface", "ip", "set", "dns", adapter,
                       "dhcp"], timeout=20)
        if rc != 0:
            errs.append("还原为自动获取失败：%s" % ((out or "").strip()[:120] or "无输出"))
    else:
        dns_list = rec.get("dns") or []
        if not dns_list:
            errs.append("备份里没有可还原的静态 DNS")
        else:
            rc, out = run(["netsh", "interface", "ip", "set", "dns", adapter,
                           "static", dns_list[0]], timeout=20)
            if rc != 0:
                errs.append("还原 DNS 失败：%s" % ((out or "").strip()[:120] or "无输出"))
            for i, d in enumerate(dns_list[1:], start=2):
                run(["netsh", "interface", "ip", "add", "dns", adapter, d,
                     "index=%d" % i], timeout=20)
    run(["ipconfig", "/flushdns"], timeout=20)
    if not errs:
        allrec = _dns_backup_load()
        allrec.pop(adapter, None)
        _dns_backup_save(allrec)
    return {"ok": not errs, "msg": "" if not errs else "；".join(errs)}


def memory_clear(command):
    """清理系统内存列表（NtSetSystemInformation）。返回前后可用内存与净释放。

    执行前后各读一次 GlobalMemoryStatusEx，算出「释放 X MB」。非管理员直接拒绝。
    """
    res = {"ok": False, "command": command, "status": None,
           "before_mb": None, "after_mb": None, "freed_mb": None, "msg": ""}
    if not is_admin():
        res["msg"] = "需要管理员权限（请以管理员身份重新运行本程序）"
        return res
    try:
        cmd_int = int(command)
    except (TypeError, ValueError):
        cmd_int = -1
    label = MEMORY_LIST_COMMANDS.get(cmd_int, "未知命令")
    try:
        before = mem_status()
        res["before_mb"] = int(before.ullAvailPhys // (1024 * 1024))
    except Exception:
        res["before_mb"] = None
    status = clear_memory_list(command)
    res["status"] = status
    try:
        after = mem_status()
        res["after_mb"] = int(after.ullAvailPhys // (1024 * 1024))
    except Exception:
        res["after_mb"] = None
    if res["before_mb"] is not None and res["after_mb"] is not None:
        res["freed_mb"] = res["after_mb"] - res["before_mb"]
    if status is None or status < 0:
        res["msg"] = "调用 NtSetSystemInformation 失败（无法发起调用）"
        return res
    if status == _STATUS_PRIVILEGE_NOT_HELD:
        res["msg"] = "权限不足：未能启用 SeProfileSingleProcessPrivilege"
        return res
    if status >= 0x80000000:
        res["msg"] = "NtSetSystemInformation 返回 NTSTATUS 0x%08X" % status
        return res
    res["ok"] = True
    res["msg"] = "已执行 %s" % label
    return res


def file_cache_set(min_mb, max_mb):
    """调整系统文件缓存（NTFS 缓存池）工作集大小。非管理员直接拒绝。

    min_mb/max_mb 为工作集大小（MB）。返回 {ok, status, msg}。
    """
    res = {"ok": False, "status": None, "min_mb": min_mb, "max_mb": max_mb,
           "msg": ""}
    if not is_admin():
        res["msg"] = "需要管理员权限（请以管理员身份重新运行本程序）"
        return res
    try:
        min_b = int(min_mb) * 1024 * 1024
        max_b = int(max_mb) * 1024 * 1024
    except (TypeError, ValueError):
        res["msg"] = "缓存大小非法"
        return res
    status = set_file_cache(min_b, max_b)
    res["status"] = status
    if status is None or status < 0:
        res["msg"] = "调用 NtSetSystemInformation 失败（无法发起调用）"
        return res
    if status == _STATUS_PRIVILEGE_NOT_HELD:
        res["msg"] = "权限不足：未能启用 SeIncreaseQuotaPrivilege"
        return res
    if status >= 0x80000000:
        res["msg"] = "NtSetSystemInformation 返回 NTSTATUS 0x%08X" % status
        return res
    res["ok"] = True
    res["msg"] = "已设置系统文件缓存：最小 %s MB / 最大 %s MB" % (min_mb, max_mb)
    return res


def timer_resolution_get():
    """门面：查询系统计时器当前分辨率（毫秒）。"""
    return query_timer_resolution()


def timer_resolution_set(enable):
    """门面：提升 / 恢复系统计时器分辨率（幂等，退出时由服务端 atexit 兜底）。"""
    return set_timer_resolution(enable)


def _perf_script():
    """Return CPU temp and per-physical-disk activity (util % + R/W bytes/s).
    GPU details come from _nvidia_smi() in Python."""
    return (
        "$t=$null;"
        "try{$z=Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature"
        " -ErrorAction SilentlyContinue|Sort-Object CurrentTemperature -Descending"
        "|Select-Object -First 1;"
        "if($z){$t=[math]::Round($z.CurrentTemperature/10.0-273.15,1)}}catch{};"
        "if($null -eq $t){try{$z2=Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation"
        " -ErrorAction SilentlyContinue|Sort-Object Temperature -Descending|Select-Object -First 1;"
        "if($z2){$t=[math]::Round([double]$z2.Temperature-273.15,1)}}catch{}};"
        "if($null -eq $t){$t='NA'};"
        "'CPUTEMP='+$t;"
        "try{$d=Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk"
        " -ErrorAction SilentlyContinue|Where-Object{$_.Name -ne '_Total'}|"
        "Sort-Object Name;}catch{};"
        "if($d){foreach($x in $d){"
        "'DISK|'+$x.Name+'|'+([math]::Round([double]$x.PercentDiskTime,1))"
        "+'|'+([math]::Round([double]$x.DiskReadBytesPerSec/1MB,2))"
        "+'|'+([math]::Round([double]$x.DiskWriteBytesPerSec/1MB,2))}}"
    )



















def set_monitor_paused(on):
    """窗口最小化 / 收进托盘 → 暂停后台采样；重新显示 → 恢复。"""
    if on:
        _MON_PAUSED.set()
    else:
        _MON_PAUSED.clear()


def monitors_paused():
    """当前是否处于「窗口不可见、采样已停」的状态。"""
    return _MON_PAUSED.is_set()



















_NET_ADAPTERS_TTL = float("inf")   # 进程内永久：网卡静态信息只在启动时查一次，




_NET_FULL_SCRIPT = (
    "try{$a=@(Get-NetAdapter -ErrorAction SilentlyContinue)}catch{$a=@()};"
    "foreach($x in $a){$sp='';try{$sp=[string]$x.Speed}catch{};"
    "'ADP|'+$x.ifIndex+'|'+$x.Name+'|'+$x.InterfaceDescription+'|'+$x.Status+'|'+"
    "$x.MacAddress+'|'+$x.InterfaceType+'|'+$sp};"
    "foreach($x in @(Get-NetIPAddress -ErrorAction SilentlyContinue)){"
    "'IP|'+$x.InterfaceIndex+'|'+$x.AddressFamily+'|'+$x.IPAddress+'|'+"
    "$x.PrefixLength+'|'+$x.PrefixOrigin};"
    "foreach($x in @(Get-NetRoute -ErrorAction SilentlyContinue)){"
    "'RT|'+$x.DestinationPrefix+'|'+$x.NextHop+'|'+$x.InterfaceIndex+'|'+$x.RouteMetric};"
    "foreach($x in @(Get-DnsClientServerAddress -ErrorAction SilentlyContinue)){"
    "'DNS|'+$x.InterfaceIndex+'|'+$x.AddressFamily+'|'+($x.ServerAddresses -join ',')};"
    "foreach($x in @(Get-NetAdapterStatistics -ErrorAction SilentlyContinue)){"
    "'ST|'+$x.Name+'|'+$x.ReceivedBytes+'|'+$x.SentBytes+'|'+"
    "$x.ReceivedPacketErrors+'|'+$x.SentPacketErrors}"
)


def net_full_info():
    """全部网络信息（只读、结构化）：适配器 / IP / 路由 / DNS / 统计 / 代理。

    一次 PS 调用取回前五类（约 1~2 秒），代理读注册表（毫秒级）。
    用途：排查网络时看"到底有几张卡、各自什么 IP、走哪条路由、有没有收发包错误"。
    """
    rc, out = ps(_NET_FULL_SCRIPT, timeout=25)
    adps, ips, routes, dns, stats = [], [], [], [], []

    def _int(v):
        try:
            return int(str(v).strip())
        except (TypeError, ValueError):
            return 0

    for line in (out or "").splitlines():
        s = line.strip()
        if not s or "|" not in s:
            continue
        p = s.split("|")
        tag = p[0]
        if tag == "ADP" and len(p) >= 8:
            adps.append({"ifindex": _int(p[1]), "name": p[2], "desc": p[3],
                         "status": p[4], "mac": p[5], "media": p[6],
                         "link_bps": _int(p[7])})
        elif tag == "IP" and len(p) >= 6:
            ips.append({"ifindex": _int(p[1]), "family": p[2], "addr": p[3],
                        "prefix": p[4], "origin": p[5]})
        elif tag == "RT" and len(p) >= 5:
            routes.append({"dest": p[1], "gw": p[2], "ifindex": _int(p[3]),
                           "metric": _int(p[4])})
        elif tag == "DNS" and len(p) >= 4:
            dns.append({"ifindex": _int(p[1]), "family": p[2],
                        "servers": [x for x in (p[3] or "").split(",") if x.strip()]})
        elif tag == "ST" and len(p) >= 6:
            stats.append({"name": p[1], "rx": _int(p[2]), "tx": _int(p[3]),
                          "rx_err": _int(p[4]), "tx_err": _int(p[5])})

    proxy = {"on": False, "server": ""}
    try:
        _k = r"HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Internet Settings"
        ex, _t, data = reg_read(_k, "ProxyEnable")
        proxy["on"] = bool(ex and _int(data) == 1)
        ex2, _t2, d2 = reg_read(_k, "ProxyServer")
        proxy["server"] = str(d2 or "") if ex2 else ""
    except Exception:
        pass

    return {"ok": bool(adps or ips), "adapters": adps, "ips": ips,
            "routes": routes, "dns": dns, "stats": stats, "proxy": proxy,
            "err": "" if (adps or ips) else "读不到网络信息（系统查询失败或无网卡）"}

















def _gpu_aggregate():
    """Try to get a single aggregate GPU % from performance counters (non-NVIDIA)."""
    rc, out = ps(
        "$g=$null;"
        "try{$g=(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine"
        " -ErrorAction SilentlyContinue|Measure-Object -Property UtilizationPercentage -Sum).Sum}catch{};"
        "if($null -eq $g){try{$c=(Get-Counter '\\GPU Engine(*)\\Utilization Percentage'"
        " -ErrorAction SilentlyContinue).CounterSamples;"
        "if($c){$g=[math]::Round(($c|Measure-Object CookedValue -Sum).Sum,1)}}catch{}};"
        "if($null -eq $g){$g='NA'};"
        "$g", timeout=15)
    try:
        return float(out.strip())
    except Exception:
        return None


# 实时磁盘活动：走 PDH 性能计数器（与任务管理器同一套数据源）
#
#   1) WMI 原始样本缓存约 1s，请求比它快就会反复拿到同一个样本，看起来「不实时」；
#   2) 枚举 WMI 类要起 PowerShell，往返 1.5s 以上，做不了 1s 刷新。
# 也试过直接对 \\.\PhysicalDriveN 发 IOCTL_DISK_PERFORMANCE：非管理员下
# 返回的是 24 字节零值桩（Windows 对磁盘性能计数器有额外权限要求），不可用。
#
#   * 纯 ctypes，单次采样 <1ms，无进程启动开销 -> 真正的 1s 实时；
#   * 速率型计数器由系统在两次 collect 之间自动平均，无需自己算差值；
#   * 默认对普通用户可读，不需要管理员。
def disk_activity():
    """从常驻 PDH 磁盘查询里读一次，返回 (per_disk列表, 聚合util)。
    """
    conn = _perf_conn_get()
    dq = conn.get("disk_q")
    if dq is None:
        return None, None
    vals = dq.collect_and_read()
    if not vals:
        return None, None

    disks = []
    utils = []
    # 单个物理盘（跳过 _Total，它只用于聚合）
    for inst in conn.get("disk_inst") or []:
        if inst == "_Total":
            continue
        base = "\\PhysicalDisk(%s)" % inst
        rd = vals.get(base + "\\Disk Read Bytes/sec")
        wr = vals.get(base + "\\Disk Write Bytes/sec")
        ut = vals.get(base + "\\% Disk Time")
        idle = vals.get(base + "\\% Idle Time")
        if rd is None and wr is None and ut is None and idle is None:
            continue
        util = _disk_util(ut, idle, rd, wr)
        disks.append({
            "name": inst,
            "util": round(util, 1) if util is not None else None,
            "read_mbps": round(max(0.0, (rd or 0.0)) / 1048576.0, 2),
            "write_mbps": round(max(0.0, (wr or 0.0)) / 1048576.0, 2),
        })
        if util is not None:
            utils.append(util)

    # 聚合：优先用 _Total 的 % Disk Time，最贴近任务管理器显示
    agg = None
    tot = vals.get("\\PhysicalDisk(_Total)\\% Disk Time")
    tot_rd = vals.get("\\PhysicalDisk(_Total)\\Disk Read Bytes/sec")
    tot_wr = vals.get("\\PhysicalDisk(_Total)\\Disk Write Bytes/sec")
    tot_idle = vals.get("\\PhysicalDisk(_Total)\\% Idle Time")
    if tot is not None or tot_idle is not None:
        agg = _disk_util(tot, tot_idle, tot_rd, tot_wr)
    if agg is None and utils:
        agg = sum(utils) / float(len(utils))
    if agg is not None:
        agg = max(0.0, min(100.0, agg))
    return disks, agg


def _disk_util(disk_time, idle_time, rd_bps=None, wr_bps=None):
    """把磁盘忙碌率归一成 0~100。
    """
    busy = None
    if disk_time is not None:
        busy = float(disk_time)
        if busy > 100.0 and idle_time is not None:
            busy = 100.0 - float(idle_time)
    elif idle_time is not None:
        busy = 100.0 - float(idle_time)

    # 等效忙碌度：以 500 MB/s 作为满盘参考（SATA SSD ~550MB/s，NVMe 更高但不再线性）
    total_mbps = ((rd_bps or 0.0) + (wr_bps or 0.0)) / 1048576.0
    eff = min(100.0, total_mbps * 100.0 / 500.0)

    # 取两者较大值：SSD 上让吞吐主导，机械盘上让 % Disk Time 主导
    v = max(busy or 0.0, eff)
    if disk_time is None and idle_time is None:
        v = eff
    return max(0.0, min(100.0, v))


# 每秒刷新的轻量层：CPU 温度 + GPU 聚合 + 磁盘活动
_fast_cache = {"t": 0.0, "data": None}
_FAST_TTL = 1.0
_fast_lock = threading.Lock()

# 每 8 秒刷新的重量层：nvidia-smi 明细（进程启动 ~100ms）
_slow_cache = {"t": 0.0, "data": None}
_SLOW_TTL = 8.0
_slow_lock = threading.Lock()




def _tz_open():
    """建立热区计数器查询：优先「High Precision Temperature」（1/10 K 刻度）。
    """
    q = _PdhQuery([_HI_TZ])
    if q.open():
        q.collect_and_read()          # 丢首帧
        return q, True
    q = _PdhQuery([_RAW_TZ])
    if q.open():
        q.collect_and_read()          # 丢首帧
        return q, False
    return None, False


def _cpu_temp_pdh():
    """PDH 直读 CPU 温度(℃)。多热区取**最高**（最热区代表 CPU；取平均会把
    主板/环境/电池热区混进来拉低读数）。不可用返回 None。"""
    if _pdh is None:
        return None
    now = time.time()
    with _tz_lock:
        if _tz_conn["q"] is None or now - _tz_conn["t"] > _TZ_TTL:
            if _tz_conn["q"] is not None:
                _tz_conn["q"].close()
            q, hi = _tz_open()
            _tz_conn.update(q=q, t=now, hi=hi)
        q = _tz_conn["q"]
        if q is None:
            return None
        try:
            vals = q.collect_and_read()       # 瞬时计数器，首次 collect 即可读
        except Exception:
            _tz_conn.update(q=None, t=0.0)
            return None
        hi = _tz_conn["hi"]
    raw = [float(v) for v in vals.values() if v and float(v) > 0]
    if not raw:
        return None
    mx = max(raw)
    return round((mx / 10.0 - 273.15) if hi else (mx - 273.15), 1)




def _cpu_temp_filter(v):
    """ACPI 热区读数噪声大：实测 1s 间隔内就会 65.1 ↔ 71.1 反复跳（±3℃ 持续抖动）。
    窗口 5 中位数压掉连续尖峰 → EMA(0.35) 平滑到 ±0.5℃ 内；
    真实负载突变（>15℃，如空闲→满载）立即跟随，不迟钝。"""
    if v is None:
        return None
    _CPU_TEMP_HIST.append(v)
    del _CPU_TEMP_HIST[:-5]
    med = sorted(_CPU_TEMP_HIST)[len(_CPU_TEMP_HIST) // 2]
    prev = _CPU_TEMP_EMA["v"]
    if prev is None:
        out = med
    elif abs(med - prev) > 15:
        out = med                      # 负载突变，立即跟随
    else:
        out = round(prev * 0.65 + med * 0.35, 1)
    _CPU_TEMP_EMA["v"] = out
    return out


def cpu_temp():
    """CPU 温度(℃)：PDH 直读优先（~1ms），失败才回退 PowerShell CIM（~1s）。
    """
    with _CPU_TEMP_LOCK:
        now = time.time()
        if now - _CPU_TEMP_CACHE["t"] < _CPU_TEMP_TTL:
            return _CPU_TEMP_CACHE["v"]
        v = None
        try:
            v = _cpu_temp_pdh()
        except Exception:
            v = None
        if v is None:                      # 部分机器没有该计数器集 → 回退旧路径
            try:
                rc, out = ps(_FAST_SCRIPT, timeout=12)
                for line in (out or "").splitlines():
                    line = line.strip()
                    if line.startswith("CPUTEMP="):
                        try:
                            v = float(line.split("=", 1)[1])
                        except Exception:
                            v = None
            except Exception:
                v = None
        v = _cpu_temp_filter(v)
        _CPU_TEMP_CACHE.update(t=now, v=v)
        return v


_GPU_AGG_CACHE = {"t": 0.0, "v": None}
_GPU_AGG_TTL = 30.0          # 纯兜底值（有 PDH 时被逐卡占用覆盖），拉长到 30s 省一次 WMI


def _gpu_aggregate_cached():
    """GPU 聚合占用（兜底）。WMI 枚举约 1 秒，缓存 10 秒。"""
    with _GPU_AGG_LOCK:
        now = time.time()
        if now - _GPU_AGG_CACHE["t"] < _GPU_AGG_TTL:
            return _GPU_AGG_CACHE["v"]
        v = _gpu_aggregate()
        _GPU_AGG_CACHE.update(t=now, v=v)
        return v


_WMI_PERF = {"t": 0.0, "v": None}


def _wmi_perf_fallback():
    """PDH 磁盘不可用时的回退：走 WMI PerfFormattedData。
    """
    now = time.time()
    if _WMI_PERF["v"] is not None and now - _WMI_PERF["t"] < 4.0:
        return [dict(x) for x in _WMI_PERF["v"]]
    disks = []
    rc, out = ps(_perf_script(), timeout=25)
    for line in (out or "").splitlines():
        line = line.strip()
        if line.startswith("DISK|"):
            parts = line.split("|")
            if len(parts) >= 3:
                try:
                    util = max(0.0, min(100.0, float(parts[2])))
                except Exception:
                    util = None
                rd = wr = None
                try:
                    rd = float(parts[3])
                except Exception:
                    pass
                try:
                    wr = float(parts[4])
                except Exception:
                    pass
                disks.append({"name": parts[1], "util": util,
                              "read_mbps": rd, "write_mbps": wr})
    return disks


def _fast_fetch():
    """1 秒级：CPU 温度 + GPU 温度 + GPU 聚合占用 + 磁盘实时活动。

    四项互相独立（各自建 PDH 查询 / 起 nvidia-smi，首次实测 1~10s 波动），
    并行取 → 首次耗时 ≈ 最慢一项；之后命中 _fast_cache 直接 0s。
    """
    box = {}

    def _w_disk():
        try:
            disks, agg = disk_activity()
            if disks is None:
                disks = _wmi_perf_fallback()
                agg = (sum((d["util"] or 0) for d in disks) / len(disks)) if disks else None
            box["disks"], box["disk"] = disks, agg
        except Exception:
            box["disks"], box["disk"] = None, None

    def _w_nv():
        try:
            box["nv"] = _nvidia_smi_cached()
        except Exception:
            box["nv"] = []

    def _w_gpu():
        try:
            box["gpu"] = _gpu_aggregate_cached()
        except Exception:
            box["gpu"] = None
        try:
            box["gpu_utils"] = _gpu_engine_utils()
        except Exception:
            box["gpu_utils"] = {}

    def _w_temp():
        try:
            box["cpu_temp"] = cpu_temp()
        except Exception:
            box["cpu_temp"] = None

    ths = []
    for fn in (_w_disk, _w_nv, _w_gpu, _w_temp):
        t = threading.Thread(target=fn, daemon=True)
        ths.append(t)
        t.start()
    for t in ths:
        t.join(timeout=20)
    nv = box.get("nv") or []
    gpu_temp = next((g["temp"] for g in nv if g.get("temp") is not None), None)
    disks = box.get("disks")
    return {"cpu_temp": box.get("cpu_temp"),
            "disks": disks if disks is not None else [],
            "disk": box.get("disk"),
            "gpu": box.get("gpu"), "gpu_temp": gpu_temp,
            "gpu_utils": box.get("gpu_utils") or {}, "gpus": [],
            "realtime": True}


def _slow_fetch():
    """8 秒级：全显卡名单（PDH 引擎 LUID + nvidia-smi 温度/兜底占用）。"""
    gpus = _gpu_base()
    gpu_temp = next((g["temp"] for g in gpus if g.get("temp") is not None), None)
    return {"gpus": gpus, "gpu_temp": gpu_temp}




def _temp_loop():
    _stop = _sampler.get("stop_ev")
    while _stop is None or not _stop.is_set():
        if _MON_PAUSED.is_set():
            # 窗口最小化 / 收进托盘：温度与 GPU 采样整体停掉 —— 不读热区、
            # 不起 nvidia-smi。恢复窗口时 UI 会立刻补一次，不必等下一轮。
            time.sleep(0.2)
            continue
        idle = (time.time() - _sampler["last_read"]) > 20
        try:
            cpu_temp()
        except Exception:
            pass
        if not idle:      # 没人看的时候连 nvidia-smi / GPU 引擎也不喂
            try:
                _nvidia_smi_cached()
            except Exception:
                pass
        # GPU Engine 按 pid 聚合 → _GPU_BY_PID（CPU 调试页进程表的 GPU 占用数据源）。
        # 必须常驻喂养：概览页不开时 perf_stats 不跑，进程表的 GPU 列会全空。
        # 函数内部有 ≥0.9s 节流，与 perf_stats 撞车安全
        try:
            _gpu_engine_utils()
        except Exception:
            pass
        # 最近没人读数据（停在别的页面）就降频，避免白耗 CPU
        time.sleep(5.0 if idle else 1.0)


def temp_sampler_start():
    """惰性启动温度采样线程（只启一次，daemon 线程随进程退出）。"""
    th = _sampler.get("thread")
    if th is not None and th.is_alive():
        return
    import threading
    if _sampler.get("stop_ev") is None:
        _sampler["stop_ev"] = threading.Event()
    _sampler["stop_ev"].clear()
    th = threading.Thread(target=_temp_loop, name="wtb-temp-sampler", daemon=True)
    th.start()
    _sampler["thread"] = th


def temp_sampler_stop(wait=6.0):
    """让温度采样线程**真正退出**（不是只暂停）。

    ⚠️ 为什么需要：它是 daemon 线程，测试/退出时 `os._exit` 会硬杀进程 ——
    若当时正在 `cpu_temp()`（PDH / WMI 的 C 调用）里，会 access violation
    （实测崩溃栈：`_temp_loop` + `os._exit`）。先 set + join 再退出才干净。
    """
    ev = _sampler.get("stop_ev")
    if ev is not None:
        ev.set()
    th = _sampler.get("thread")
    if th is not None and th.is_alive():
        try:
            th.join(timeout=wait)
        except RuntimeError:
            pass
    if th is None or not th.is_alive():
        _sampler["thread"] = None


def stop_samplers(wait=6.0):
    """退出前停掉全部后台采样线程（温度 + 网络），供测试脚本 / 收尾流程调用。"""
    try:
        temp_sampler_stop(wait)
    except Exception:
        pass
    try:
        from services.net import net_sampler_stop
        net_sampler_stop(wait)
    except Exception:
        pass


def uac_status():
    """UAC 是否开启（只读注册表 EnableLUA）。True/False/None（读不到）。"""
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                           r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System")
        try:
            v, _t = winreg.QueryValueEx(k, "EnableLUA")
            return bool(v)
        finally:
            winreg.CloseKey(k)
    except Exception:
        return None


_FW_BASE = r"HKLM\SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy"
_FW_PROFILES = ("DomainProfile", "StandardProfile", "PublicProfile")


def firewall_status():
    """防火墙是否全开（Domain/Private/Public 三个配置文件全部 Enabled）。
    直接读注册表 EnableFirewall（毫秒级）；三态：True 全开 / False 有 profile 关闭 / None 读不到。"""
    try:
        vals = [_reg_dword(_FW_BASE + "\\" + p, "EnableFirewall")
                for p in _FW_PROFILES]
        if any(v == 0 for v in vals):
            return False            # 明确有 profile 关闭
        if all(v == 1 for v in vals):
            return True             # 三个都开
        return None                 # 有读不到（None）且没看到 0 → 不确定
    except Exception:
        return None


def battery_status():
    """电源来源（只读 GetSystemPowerStatus）。{has_battery, ac, pct} / None。"""
    import ctypes
    from ctypes import wintypes

    class _SP(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte),
                    ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte),
                    ("Reserved1", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_uint32),
                    ("BatteryFullLifeTime", ctypes.c_uint32)]

    k32 = ctypes.windll.kernel32
    k32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(_SP)]
    k32.GetSystemPowerStatus.restype = wintypes.BOOL
    try:
        st = _SP()
        if not k32.GetSystemPowerStatus(ctypes.byref(st)):
            return None
        pct = st.BatteryLifePercent
        return {"has_battery": st.BatteryFlag != 128,      # 128 = 无电池
                "ac": st.ACLineStatus == 1,                # 1 = 已接通
                "pct": pct if 0 <= pct <= 100 else None}
    except Exception:
        return None


_VIDEO_SUB = "7516b95f-f776-4464-8c53-06167f40cc99"    # SUB_VIDEO
_VIDEOIDLE = "3c0bc021-c8a8-4e07-a973-6b14cbcb2b7e"    # 熄屏超时


def screen_timeouts():
    """当前计划的熄屏超时（秒）{ac, dc}（只读 powercfg -q，约 0.2s）。"""
    rc, out = run(["powercfg", "-q", "SCHEME_CURRENT", _VIDEO_SUB, _VIDEOIDLE],
                  timeout=30)
    if rc != 0:
        return None
    vals = {}
    for line in (out or "").splitlines():
        line = line.strip()
        if "索引" in line and "0x" in line:
            try:
                v = int(line.rsplit("0x", 1)[1].split()[0], 16)
            except Exception:
                continue
            key = "dc" if ("直流" in line or "DC" in line.upper()) else "ac"
            vals.setdefault(key, v)
    return vals or None


def perf_stats():
    """CPU temp, GPU list, disk list. Values are None when unsupported.
    """
    temp_sampler_start()          # 温度由后台线程预热，这里读到的永远是 1 秒内的新值
    _sampler["last_read"] = time.time()      # 有人在看 → 采样线程保持 1 秒频率
    now = time.time()

    fast = _fast_cache["data"]
    if fast is None or now - _fast_cache["t"] >= _FAST_TTL:
        with _fast_lock:
            if _fast_cache["data"] is None or time.time() - _fast_cache["t"] >= _FAST_TTL:
                fast = _fast_fetch()
                _fast_cache.update(t=time.time(), data=fast)
            else:
                fast = _fast_cache["data"]

    slow = _slow_cache["data"]
    if slow is None or now - _slow_cache["t"] >= _SLOW_TTL:
        with _slow_lock:
            if _slow_cache["data"] is None or time.time() - _slow_cache["t"] >= _SLOW_TTL:
                slow = _slow_fetch()
                _slow_cache.update(t=time.time(), data=slow)
            else:
                slow = _slow_cache["data"]

    data = dict(fast)
    data.update(slow)
    # GPU 温度用 1s 级的实时值（slow 里那份是 8s 的，只作兜底）
    ft = fast.get("gpu_temp")
    if ft is not None:
        data["gpu_temp"] = ft
    utils = data.get("gpu_utils") or {}
    if data.get("gpus"):
        for g in data["gpus"]:
            live = utils.get(g["luid"]) if g.get("luid") is not None else None
            g["util"] = live if live is not None else g.get("nv_util")
            # N 卡温度回填实时值，让 GPU 详情卡也每秒更新
            if ft is not None:
                nm = (g.get("name") or "").lower()
                if g.get("nv_util") is not None or "nvidia" in nm or "geforce" in nm:
                    g["temp"] = int(round(ft))
        vals = [g["util"] for g in data["gpus"] if g.get("util") is not None]
        if vals:
            data["gpu"] = max(0.0, min(100.0, sum(vals) / float(len(vals))))
    return data




def oem_info():
    """读 `HKLM\\...\\OEMInformation` 的 6 字段。返回 `{values, has_backup, logo}`。"""
    values = {}
    if winreg is not None:
        for name, _typ, data in _reg_values("HKLM", OEM_SUB, cap=64):
            if name in OEM_FIELDS:
                values[name] = str(data)
    has_backup = os.path.exists(OEM_JSON) or bool(_oem_reg_backup())
    return {"values": values, "has_backup": has_backup,
            "logo": values.get("Logo", "")}


def _oem_reg_backup():
    """找最新的 OEM .reg 备份（BK_OEM / BK_REGISTRY 都扫）。没有返回 ""。"""
    cands = []
    for d in (BK_OEM, BK_REGISTRY):
        if not os.path.isdir(d):
            continue
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for nm in names:
            if not nm.lower().endswith(".reg"):
                continue
            if "oeminformation" not in nm.lower():
                continue
            fp = os.path.join(d, nm)
            try:
                cands.append((os.path.getmtime(fp), fp))
            except OSError:
                continue
    if not cands:
        return ""
    cands.sort(reverse=True)
    return cands[0][1]


def _oem_valid_url(u):
    """SupportURL 允许为空；非空时必须能解析出 http/https 主机。"""
    u = (u or "").strip()
    if not u:
        return True
    if len(u) > 2048:
        return False
    try:
        p = urlparse(u)
        return p.scheme.lower() in ("http", "https") and bool(p.netloc)
    except ValueError:
        return False


def _oem_write_snapshot(snap):
    """按 `{name: [text, type, created]}` 快照写回 6 字段。

    created=1 表示原本不存在 → 删除该值；created=0 → 写回原值。
    返回失败字段列表。
    """
    fails = []
    for name in OEM_FIELDS:
        v = snap.get(name)
        if v is None:
            # 旧快照没有这个字段 → 按「原本不存在」处理，删除
            reg_delete(OEM_PATH, name)
            ex, _t, _d = reg_read(OEM_PATH, name)
            if ex:
                fails.append(name + "（删除后仍存在）")
            continue
        try:
            text, typ, created = (list(v) + [0, 0, 0])[:3]
        except (TypeError, ValueError):
            fails.append(name + "（快照格式异常）")
            continue
        try:
            if created:
                reg_delete(OEM_PATH, name)
                ex, _t, _d = reg_read(OEM_PATH, name)
                if ex:
                    fails.append(name + "（删除后仍存在）")
            else:
                reg_write(OEM_PATH, name, "REG_SZ", "" if text is None else str(text))
                ex, _t, got = reg_read(OEM_PATH, name)
                if not ex or str(got) != str("" if text is None else text):
                    fails.append(name + "（回读不一致）")
        except OSError as e:
            fails.append("%s（%s）" % (name, e))
    return fails


def _oem_restore_json():
    """按 oem_original.json 值级快照还原（原本不存在的字段删除）。"""
    if not os.path.isfile(OEM_JSON):
        return {"ok": False, "msg": "没有找到 OEM 值级备份"}
    try:
        with open(OEM_JSON, "r", encoding="utf-8") as f:
            snap = (json.load(f) or {}).get("values") or {}
    except (OSError, ValueError) as e:
        return {"ok": False, "msg": "OEM 值级备份读取失败：%s" % e}
    fails = _oem_write_snapshot(snap)
    if fails:
        return {"ok": False,
                "msg": "部分字段还原失败：%s。备份已保留，可重试。" % "、".join(fails[:3])}
    return {"ok": True, "msg": "已按值级快照还原 OEM 信息"}




def oem_restore():
    """还原 OEM 信息：优先值级快照，缺失则 fallback 到 .reg 备份。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限（UAC 提权被拒绝）"}
    if os.path.exists(OEM_JSON):
        r = _oem_restore_json()
        if r.get("ok"):
            return r
        # 值级还原失败，继续尝试 .reg 兜底（下面的逻辑会带上失败原因）
        json_note = r.get("msg") or ""
    else:
        json_note = ""
    reg = _oem_reg_backup()
    if not reg:
        return {"ok": False, "msg": json_note or "没有找到 OEM 备份"}
    rr = reg_backup_restore(reg)
    if rr.get("ok"):
        return {"ok": True, "msg": "已按 .reg 备份还原 OEM 信息"}
    return {"ok": False, "msg": "值级与 .reg 还原均失败：%s" % (rr.get("msg") or json_note)}


def oem_open_sysprops():
    """打开「系统属性」面板（rundll32 sysdm.cpl），不阻塞调用方。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限"}
    try:
        subprocess.Popen(["rundll32", "shell32.dll,Control_RunDLL", "sysdm.cpl"],
                         creationflags=0x08000000)
        return {"ok": True, "msg": "已打开系统属性面板"}
    except Exception as e:
        return {"ok": False, "msg": "打开失败：%s" % e}


# =====================================================================
# 体检（功能 1）：只读聚合 6 类检查 + 按 kind 分发修复
# =====================================================================
# 6 类等权、每类约 16 分；severity 倍率先写死（可调后置）。各 issue 的
# `deduct` 已经是**按倍率折算后的最终扣分**，`score_health` 只做求和。
_SEV_FACTOR = {"high": 1.0, "mid": 0.6, "low": 0.3}
_HEALTH_CATS = (
    ("disk", "磁盘空间"), ("startup", "启动项"), ("junk", "垃圾文件"),
    ("network", "网络"), ("dns", "DNS"), ("security", "安全设置"),
)
# 6 类扣分倍率的缺省值：1.0 = 等权（与旧版行为完全一致）。
HEALTH_WEIGHT_DEFAULTS = {"disk": 1.0, "startup": 1.0, "junk": 1.0,
                          "network": 1.0, "dns": 1.0, "security": 1.0}
# 倍率上下限：防止用户把某类设成 0（完全失效）或设超大值（分数失真）。
_HEALTH_WEIGHT_MIN = 0.5
_HEALTH_WEIGHT_MAX = 2.0

# 最近一次体检结果（进程级缓存）。概览页顶部「系统健康分」统一用它显示体检得分，
# 与体检页的得分同一口径，避免两套算法打架（2026-11-19 用户反馈「结果没同步」）。
_LAST_HEALTH = None


def _health_weight(cat, weights):
    """取某类权重：缺省 1.0，非法值回落到 1.0，并夹在 [0.5, 2.0]。"""
    w = 1.0
    try:
        w = float((weights or {}).get(cat, 1.0))
    except (TypeError, ValueError, AttributeError):
        w = 1.0
    return max(_HEALTH_WEIGHT_MIN, min(_HEALTH_WEIGHT_MAX, w))


def _health_issue(iid, category, name, severity, deduct, detail, fix=None):
    return {"id": iid, "category": category, "name": name,
            "severity": severity, "deduct": int(deduct),
            "detail": detail, "fix": fix or {}}


def health_scan(on_progress=None, weights=None):
    """串行跑 6 类只读检查，`on_progress(cat, done, total)` 线程内回调。

    `weights`：`{category id → 倍率 float}`，缺省 1.0。倍率只折算每类的
    `deduct`（进而影响总分），**不改变** issue 的生成、数量与 severity。

    返回 `{score, grade, issues, checks, time}`。
    """
    import time as _t
    t0 = _t.time()
    checks, issues = [], []
    total = len(_HEALTH_CATS)

    def step(cat, done):
        if on_progress is not None:
            try:
                on_progress(cat, done, total)
            except Exception:
                pass

    def push(cat, cat_name, items):
        ok = not items
        sev = "" if ok else max((x["severity"] for x in items),
                                key=lambda s: {"high": 3, "mid": 2, "low": 1}.get(s, 0))
        w = _health_weight(cat, weights)
        # 给每条 issue 补「折算后扣分」，让问题表「扣分」列与总分一致。
        # 类总扣分 = 各条折算扣分之和（先单条取整再加总），保证「问题清单扣分之和
        # 恒等于总分扣分」——否则权重非 1.0 且多条低分项时，先求和再取整会差 1 分。
        for x in items:
            x["weighted_deduct"] = int(int(x.get("deduct") or 0) * w)
        deduct = sum(int(x.get("weighted_deduct") or 0) for x in items)
        checks.append({"category": cat, "name": cat_name, "ok": ok,
                       "severity": sev, "deduct": deduct,
                       "detail": "；".join(x["detail"] for x in items) or "正常",
                       "issues": items})
        issues.extend(items)

    # 1 磁盘空间（系统盘）
    step("disk", 1)
    disk_items = []
    sysdrive = ((os.environ.get("SystemDrive") or "C:").rstrip("\\") + "\\").upper()
    disk = next((d for d in disks() if str(d.get("drive", "")).upper() == sysdrive), None)
    if disk:
        pct = float(disk.get("percent") or 0)
        free = int(disk.get("free") or 0)
        if pct >= 90:
            disk_items.append(_health_issue(
                "disk_low", "disk", "系统盘可用空间不足",
                "high", 8,
                "系统盘 %s 已用 %.1f%%，仅剩 %s" % (sysdrive, pct, _fmt_b(free)),
                {"kind": "goto", "target": "cleanup"}))
        elif pct >= 80:
            disk_items.append(_health_issue(
                "disk_low", "disk", "系统盘可用空间偏少",
                "mid", 4,
                "系统盘 %s 已用 %.1f%%，剩余 %s" % (sysdrive, pct, _fmt_b(free)),
                {"kind": "goto", "target": "cleanup"}))
    push("disk", "磁盘空间", disk_items)

    # 2 启动项（第三方已启用 > 阈值）
    step("startup", 2)
    startup_items = []
    try:
        ups = [s for s in list_startup()
               if s.get("enabled") and not s.get("folder")
               and s.get("kind") not in ("runonce",)
               and (s.get("publisher") or s.get("exe"))
               and str(s.get("exe") or "").lower().startswith(_WINROOT) is False]
    except Exception:
        ups = []
    if len(ups) > 8:
        names = "、".join(x.get("name") for x in ups[:6])
        startup_items.append(_health_issue(
            "startup_many", "startup", "开机启动项过多",
            "mid", 4, "检测到 %d 个第三方启动项（%s…），拖慢开机速度"
            % (len(ups), names),
            {"kind": "goto", "target": "startup"}))
    push("startup", "启动项", startup_items)

    # 3 垃圾文件（recommend 级 > 1GB）
    step("junk", 3)
    junk_items = []
    big = []
    try:
        for t in junk_targets():
            if t.get("level") != "recommend":
                continue
            r = junk_item_size(t["id"])
            if r and int(r.get("size") or 0) >= 200 * 1024 * 1024:
                big.append(r)
    except Exception:
        big = []
    if big:
        tot = sum(int(r.get("size") or 0) for r in big)
        if tot >= 1024 ** 3:
            junk_items.append(_health_issue(
                "junk_big", "junk", "可清理垃圾较多",
                "high" if tot >= 3 * 1024 ** 3 else "mid",
                8 if tot >= 3 * 1024 ** 3 else 4,
                "建议清理约 %s：%s" % (_fmt_b(tot),
                                       "、".join(r.get("name") for r in big[:5])),
                {"kind": "clean_junk", "target": [r["id"] for r in big]}))
    push("junk", "垃圾文件", junk_items)

    # 4 网络
    step("network", 4)
    net_items = []
    try:
        nd = net_diagnose()
    except Exception:
        nd = None
    if nd:
        bad = [s for s in nd.get("steps", []) if not s.get("ok")]
        if bad:
            net_items.append(_health_issue(
                "network_fail", "network", "网络存在异常",
                "high" if len(bad) >= 3 else "mid",
                8 if len(bad) >= 3 else 4,
                "；".join("%s：%s" % (s.get("name"), s.get("detail"))
                          for s in bad[:4]),
                {"kind": "net_repair", "target": ["flushdns", "registerdns", "arpr"]}))
    push("network", "网络", net_items)

    # 5 DNS
    step("dns", 5)
    dns_items = []
    try:
        dr = dns_test(mode="local")
    except Exception:
        dr = []
    if dr:
        best = dr[0]
        if not best.get("ok"):
            dns_items.append(_health_issue(
                "dns_fail", "dns", "DNS 解析异常",
                "high", 6, "没有可用的 DNS 服务器（测速全部超时）",
                {"kind": "dns_apply", "target": ["223.5.5.5", "119.29.29.29"]}))
        elif best.get("ms") is not None and best["ms"] > 200:
            dns_items.append(_health_issue(
                "dns_slow", "dns", "DNS 响应偏慢",
                "mid", 3, "当前最快 DNS %s（%s）延迟 %.0fms"
                % (best.get("name"), best.get("ip"), best["ms"]),
                {"kind": "dns_apply", "target": ["223.5.5.5", "119.29.29.29"]}))
    push("dns", "DNS", dns_items)

    # 6 安全设置（防火墙/更新修复；Defender 只提示不自动开启）
    step("security", 6)
    sec_items = []
    fw = firewall_status()
    if fw is False:
        sec_items.append(_health_issue(
            "sec_firewall", "security", "防火墙未全部开启",
            "mid", 4, "至少一个网络配置文件的防火墙处于关闭状态",
            {"kind": "firewall_enable"}))
    upd = update_status()
    if upd and (upd.get("blocked") or upd.get("paused")):
        sec_items.append(_health_issue(
            "sec_update", "security", "Windows 更新未正常工作",
            "mid", 4, "；".join(upd.get("reasons") or ["更新被关闭/暂停"]),
            {"kind": "update_on"}))
    df = defender_status()
    if df is not None and df.get("effectively_off"):
        sec_items.append(_health_issue(
            "sec_defender", "security", "Windows Defender 已关闭",
            "low", 1, "实时保护与防病毒均已关闭（仅提示，不自动开启）",
            {}))
    push("security", "安全设置", sec_items)

    from services.health import score_health
    score, grade = score_health(checks)
    result = {"score": score, "grade": grade, "issues": issues,
              "checks": checks, "time": round(_t.time() - t0, 1)}
    global _LAST_HEALTH
    _LAST_HEALTH = result
    return result


def last_health_result():
    """返回最近一次体检结果（未体检过则为 None）。概览页顶部统一显示它。"""
    return _LAST_HEALTH


def dns_apply(servers):
    """把已启用网卡的 DNS 服务器设为指定地址（Set-DnsClientServerAddress）。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限"}
    servers = [str(s).strip() for s in (servers or [])
               if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", str(s).strip())]
    if not servers:
        return {"ok": False, "msg": "没有有效的 DNS 服务器地址"}
    arr = ",".join("'%s'" % s for s in servers)
    rc, out = ps("Get-NetAdapter | Where-Object Status -eq 'Up' | "
                 "Set-DnsClientServerAddress -ServerAddresses @(%s) "
                 "-ErrorAction SilentlyContinue" % arr, timeout=60)
    if rc == 0:
        return {"ok": True, "msg": "已将 DNS 设为：%s" % "、".join(servers)}
    return {"ok": False, "msg": "设置 DNS 失败：%s" % (out or "").strip()[:160]}


def firewall_enable():
    """开启所有网络配置文件的防火墙（Set-NetFirewallProfile）。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限"}
    rc, out = ps("Set-NetFirewallProfile -All -Enabled True", timeout=60)
    if rc == 0:
        return {"ok": True, "msg": "已开启防火墙"}
    return {"ok": False, "msg": "开启防火墙失败：%s" % (out or "").strip()[:160]}


def health_fix(issue):
    """按 issue 的 `fix.kind` 分发到既有写函数。"""
    if not is_admin():
        return {"ok": False, "msg": "需要管理员权限"}
    fix = (issue or {}).get("fix") or {}
    kind = fix.get("kind")
    target = fix.get("target") or {}
    if kind == "toggle_startup":
        r = set_startup_enabled(target.get("hive"), target.get("sub"),
                                target.get("name"), folder=bool(target.get("folder")),
                                on=bool(target.get("on")))
        return {"ok": bool((r or {}).get("ok")), "msg": (r or {}).get("msg") or ""}
    if kind == "clean_junk":
        res = clean_junk(target or [], recycle=True)
        freed = sum(int(r.get("freed") or 0) for r in res)
        return {"ok": True, "msg": "已清理 %s" % _fmt_b(freed),
                "results": res}
    if kind == "net_repair":
        res = net_repair(target or [])
        ok = all(r.get("ok") for r in res) if res else False
        return {"ok": ok, "msg": "已执行网络修复 %d 项" % len(res),
                "results": res}
    if kind == "dns_apply":
        return dns_apply(target)
    if kind == "firewall_enable":
        return firewall_enable()
    if kind == "update_on":
        res = set_update(True)
        ok = all(r.get("ok") for r in res) if res else False
        return {"ok": ok, "msg": "已尝试恢复 Windows 更新", "results": res}
    if kind == "goto":
        return {"ok": True, "goto": target or "", "msg": "请到对应页面处理"}
    return {"ok": False, "msg": "该问题不支持自动修复"}




# =====================================================================
# 系统盘深度清理（功能 3）：DISM 不可逆、放最后；旧驱动删前备份
# =====================================================================
def _winsxs_is_resetbase(cmd):
    """断言辅助：命令里是否带 /ResetBase（DISM 不可逆开关，仅专家模式允许）。"""
    return any(str(a).lower() == "/resetbase" for a in (cmd or []))


def _deepclean_append_resetbase(cmd):
    """给组件清理命令追加不可逆开关 /ResetBase（仅专家模式调用）。

    ⚠️ 防重复：命令已含 /ResetBase 时不再追加（避免拼出两个 /ResetBase）。
    """
    _cmd = list(cmd or [])
    if any(str(a).lower() == "/resetbase" for a in _cmd):
        return _cmd
    return _cmd + ["/ResetBase"]




def dism_winsxs_analyze(timeout=120):
    """`Dism /Online /Cleanup-Image /AnalyzeComponentStore`，返回可回收空间估算。"""
    cmd = ["Dism", "/Online", "/Cleanup-Image", "/AnalyzeComponentStore"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="mbcs", errors="replace",
                           timeout=timeout, creationflags=0x08000000)
    except subprocess.TimeoutExpired:
        return {"reclaimable": -1, "detail": "DISM 分析超时"}
    except Exception as e:
        return {"reclaimable": -1, "detail": "调用 DISM 失败：%s" % e}
    out = (r.stdout or "") + (r.stderr or "")
    reclaimable = 0
    recommended = False
    for line in out.splitlines():
        low = line.lower()
        if "reclaimable" in low or "可回收" in line or "回收" in line:
            reclaimable = _parse_size_text(line)
        if "cleanup recommended" in low or "清理建议" in line:
            recommended = ("yes" in low) or ("是" in line)
    detail_lines = [l.strip() for l in out.splitlines()
                    if l.strip() and ("reclaimable" in l.lower() or "回收" in l
                                      or "cleanup recommended" in l.lower()
                                      or "清理建议" in l or "建议" in l)]
    return {"reclaimable": reclaimable, "recommended": recommended,
            "detail": "；".join(detail_lines[:4]) or ("返回码 %d" % r.returncode)}


def _oem_driver_packages():
    """列出第三方驱动包（published 形如 oemXX.inf）。"""
    from services import drivers as D
    out = []
    for d in D.enum_drivers():
        pn = str(d.get("published") or "")
        if pn.lower().startswith("oem") and pn.lower().endswith(".inf"):
            out.append(d)
    return out


def _driver_repo_size(original):
    """按「原始名称」在 FileRepository 里找对应目录并算大小。"""
    base = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                        r"System32\DriverStore\FileRepository")
    orig = str(original or "").strip().lower()
    if not orig.endswith(".inf") or not os.path.isdir(base):
        return 0
    size = 0
    try:
        for nm in os.listdir(base):
            if nm.lower().startswith(orig + "_"):
                s, _n = dir_size(os.path.join(base, nm))
                size += s
    except OSError:
        pass
    return size


def deepclean_scan(on_progress=None):
    """扫描 5 组可清理项。返回 `{groups:[{id, group, name, size, reclaimable,
    reversible, risk, detail, cmd, path}]}`（path 为对应真实目录，可定位）。

    B1 增量：把原「DISM / 交付优化缓存」拆成 `delivery_opt` + `dism_logs` 两组，
    使「更新清理」能精确只勾低风险项；每组新增 `risk`（低/中/不可逆）。
    """
    win = os.environ.get("SystemRoot", r"C:\Windows")
    groups = []

    def step(name, done):
        if on_progress is not None:
            try:
                on_progress(name, done, 5)
            except Exception:
                pass

    step("WinSxS", 1)
    a = dism_winsxs_analyze()
    groups.append({"id": "winsxs", "group": "系统组件",
                   "name": "WinSxS 组件存储清理",
                   "size": max(0, int(a.get("reclaimable") or 0)),
                   "reclaimable": int(a.get("reclaimable") or 0),
                   "reversible": False, "risk": "不可逆",
                   "detail": a.get("detail") or "",
                   "path": os.path.join(win, "WinSxS"),
                   "cmd": "Dism /Online /Cleanup-Image /StartComponentCleanup"})

    step("旧驱动", 2)
    pkgs = _oem_driver_packages()
    drv_size = sum(_driver_repo_size(d.get("original")) for d in pkgs)
    groups.append({"id": "drivers", "group": "驱动",
                   "name": "旧版驱动包（%d 个 oem*.inf）" % len(pkgs),
                   "size": drv_size, "reclaimable": drv_size,
                   "reversible": True, "risk": "中",
                   "detail": "删除前先 pnputil /export-driver 备份到备份目录",
                   "path": os.path.join(win, r"System32\DriverStore\FileRepository"),
                   "cmd": "pnputil /delete-driver <oemXX.inf>"})

    step("更新缓存", 3)
    wu = junk_item_size("wu_cache") or {}
    groups.append({"id": "wu_cache", "group": "更新",
                   "name": "Windows 更新下载缓存",
                   "size": int(wu.get("size") or 0),
                   "reclaimable": int(wu.get("size") or 0),
                   "reversible": False, "risk": "低",
                   "detail": "SoftwareDistribution\\Download",
                   "path": os.path.join(win, r"SoftwareDistribution\Download"),
                   "cmd": "停 wuauserv → 清理 → 启动"})

    step("交付优化", 4)
    do = junk_item_size("delivery_opt") or {}
    groups.append({"id": "delivery_opt", "group": "系统缓存",
                   "name": "交付优化缓存 (DeliveryOptimization)",
                   "size": int(do.get("size") or 0),
                   "reclaimable": int(do.get("size") or 0),
                   "reversible": False, "risk": "低",
                   "detail": "SoftwareDistribution\\DeliveryOptimization",
                   "path": os.path.join(win, r"SoftwareDistribution\DeliveryOptimization"),
                   "cmd": "clean_junk"})

    step("系统日志", 5)
    wl = junk_item_size("win_logs") or {}
    groups.append({"id": "dism_logs", "group": "系统缓存",
                   "name": "DISM / CBS 系统日志",
                   "size": int(wl.get("size") or 0),
                   "reclaimable": int(wl.get("size") or 0),
                   "reversible": False, "risk": "低",
                   "detail": "Windows\\Logs（DISM/CBS 日志）",
                   "path": os.path.join(win, "Logs"),
                   "cmd": "clean_junk"})
    return {"groups": groups}






def deepclean_run(ids, on_each=None, expert=False, on_progress=None):
    """逐组执行深度清理。`on_each(id, ok, freed, note, manual_cmd)` 线程内回调；
    `on_progress(stage_name, done, total)` 阶段性进度（每组开始各 emit 一次）。
    普通路径（expert=False）绝不使用不可逆组件清理；仅专家入口允许。

    返回 `{results:[{id,ok,freed,note,manual_cmd}], before, after, net}`：
    `before/after` 是 WinSxS 可回收量清理前后对比，`net = max(0, before-after)`。
    """
    if not is_admin():
        return {"results": [{"id": "", "ok": False, "freed": 0,
                             "note": "需要管理员权限", "manual_cmd": ""}],
                "before": 0, "after": 0, "net": 0}
    results = []
    total = len(ids or []) or 1

    def emit(gid, ok, freed, note, manual):
        results.append({"id": gid, "ok": ok, "freed": freed, "note": note,
                        "manual_cmd": manual})
        if on_each is not None:
            try:
                on_each(gid, ok, freed, note, manual)
            except Exception:
                pass

    def progress(stage_name, done):
        if on_progress is not None:
            try:
                on_progress(stage_name, done, total)
            except Exception:
                pass

    before = after = 0
    if "winsxs" in (ids or []):
        _pre = dism_winsxs_analyze()
        before = max(0, int(_pre.get("reclaimable") or 0))

    for done, gid in enumerate(ids or [], 1):
        progress(gid, done)
        if gid == "winsxs":
            cmd = ["Dism", "/Online", "/Cleanup-Image", "/StartComponentCleanup"]
            if expert:
                cmd = _deepclean_append_resetbase(cmd)
            if not expert and _winsxs_is_resetbase(cmd):
                emit(gid, False, 0, "内部错误：普通清理命令含不可逆开关（已拦截）", "")
                continue
            try:
                r = subprocess.run(cmd, capture_output=True, text=True,
                                   encoding="mbcs", errors="replace",
                                   timeout=900, creationflags=0x08000000)
                txt = (r.stdout or "") + (r.stderr or "")
                ok = r.returncode == 0
                tail = txt.strip().splitlines()
                note = ("DISM 组件存储清理完成" if ok
                        else "DISM 清理失败：%s" % (tail[-1][:160] if tail else "无输出"))
                emit(gid, ok, 0, note, "" if ok else " ".join(cmd))
            except subprocess.TimeoutExpired:
                emit(gid, False, 0, "DISM 清理超时", " ".join(cmd))
            except Exception as e:
                emit(gid, False, 0, "DISM 清理失败：%s" % e, " ".join(cmd))
            # 清理后回读 AnalyzeComponentStore，算净释放
            _post = dism_winsxs_analyze()
            after = max(0, int(_post.get("reclaimable") or 0))
        elif gid == "drivers":
            pkgs = _oem_driver_packages()
            if not pkgs:
                emit(gid, True, 0, "没有找到第三方驱动包", "")
                continue
            backed, backup_fail = [], []
            for d in pkgs:
                r = driver_package_backup(d["published"])
                (backed if r.get("ok") else backup_fail).append(d["published"])
            deleted, del_fail, manuals = [], [], []
            freed = 0
            for d in pkgs:
                pn = d["published"]
                if pn in backup_fail:
                    continue
                freed += _driver_repo_size(d.get("original"))
                r = driver_package_delete(pn)
                (deleted if r.get("ok") else del_fail).append(pn)
                if not r.get("ok") and r.get("manual_cmd"):
                    manuals.append(r.get("manual_cmd"))
            note = "已备份 %d、删除 %d" % (len(backed), len(deleted))
            if backup_fail:
                note += "；备份失败 %d 个（未删除）" % len(backup_fail)
            if del_fail:
                note += "；删除失败 %d 个" % len(del_fail)
            emit(gid, not del_fail, freed, note, "；".join(manuals[:5]))
        elif gid == "wu_cache":
            set_service("wuauserv", "stop")
            res = clean_junk(["wu_cache"], recycle=True)
            set_service("wuauserv", "start")
            freed = sum(int(r.get("freed") or 0) for r in res)
            ok = all(r.get("ok") for r in res) if res else True
            emit(gid, ok, freed, "已清理 Windows 更新下载缓存", "")
        elif gid == "delivery_opt":
            res = clean_junk(["delivery_opt"], recycle=True)
            freed = sum(int(r.get("freed") or 0) for r in res)
            ok = all(r.get("ok") for r in res) if res else True
            emit(gid, ok, freed, "已清理交付优化缓存", "")
        elif gid == "dism_logs":
            res = clean_junk(["win_logs"], recycle=True)
            freed = sum(int(r.get("freed") or 0) for r in res)
            ok = all(r.get("ok") for r in res) if res else True
            emit(gid, ok, freed, "已清理 DISM / CBS 系统日志", "")
        else:
            emit(gid, False, 0, "未知清理组：%s" % gid, "")
    return {"results": results, "before": before, "after": after,
            "net": max(0, before - after)}


def deepclean_run_expert(ids, on_each=None):
    """专家模式深度清理：选中 winsxs 时追加 /ResetBase（不可逆，删除所有被取代
    组件，之后无法装回旧更新/回滚）。入口必须经过三重确认后方可调用。"""
    return deepclean_run(ids, on_each=on_each, expert=True)


# ============================================================================
# Windows 修复（更新组件重置 / SFC 系统文件检查 / DISM 组件存储修复）
# 安全约定：全部要求管理员；缓存目录只「重命名成 .old」(可手动回滚)、绝不直删；
# 服务只把「被禁用(4)」的恢复成手动，不动用户正常配置；每步回读、如实报成败。
# ============================================================================
_WU_REPAIR_SVCS = ("wuauserv", "bits", "cryptsvc", "msiserver", "UsoSvc", "dosvc")
_WU_REPAIR_DLLS = (
    "atl.dll", "urlmon.dll", "mshtml.dll", "shdocvw.dll", "browseui.dll",
    "jscript.dll", "vbscript.dll", "scrrun.dll", "msxml.dll", "msxml3.dll",
    "msxml6.dll", "actxprxy.dll", "softpub.dll", "wintrust.dll", "dssenh.dll",
    "rsaenh.dll", "oleaut32.dll", "ole32.dll", "shell32.dll", "wuapi.dll",
    "wups.dll", "wups2.dll", "wuwebv.dll")


def win_update_repair(on_step=None):
    """重置 Windows Update 组件（修复「检查更新报错 / 一直转圈 / 0x8007 系列」）。

    停服务 → 重命名 SoftwareDistribution/catroot2（.old 可回滚）→ 重置 WinHTTP 代理
    → 重注册 WU DLL → 恢复并启动服务 → 回读。每步走 on_step(name, ok, note) 回调。
    返回 {ok, steps:[{name,ok,note}], note}。
    """
    res = {"ok": False, "steps": [], "note": ""}
    if not is_admin():
        res["note"] = "需要管理员权限（请以管理员身份重新运行）"
        return res
    win = os.environ.get("SystemRoot") or r"C:\Windows"

    def step(name, ok, note=""):
        res["steps"].append({"name": name, "ok": bool(ok), "note": note})
        if on_step is not None:
            try:
                on_step(name, bool(ok), note)
            except Exception:
                pass

    # ① 停止相关服务（个别失败不阻断，后面会尝试重启）
    stop_res = {}
    for svc in _WU_REPAIR_SVCS:
        try:
            ok, _n = set_service(svc, "stop")
        except Exception:
            ok = False
        stop_res[svc] = ok
    step("① 停止更新相关服务", True,
         "、".join("%s%s" % (s, "✓" if ok else "✗") for s, ok in stop_res.items()))

    # ② 重命名缓存目录（.old 可回滚，绝不直接删）
    renamed = []
    for rel in ("SoftwareDistribution", r"System32\catroot2"):
        p = os.path.join(win, rel)
        if not os.path.isdir(p):
            continue
        old = p + ".old"
        try:
            if os.path.exists(old):
                shutil.rmtree(old, ignore_errors=True)
            os.rename(p, old)
            renamed.append(os.path.basename(rel))
        except OSError:
            pass
    step("② 重置更新缓存目录", bool(renamed),
         ("已重命名为 .old：%s" % "、".join(renamed)) if renamed
         else "未能重命名（服务可能仍占用，重启后系统会自动重建该目录）")

    # ③ 重置 WinHTTP 代理
    rc, out = run(["netsh", "winhttp", "reset", "proxy"], timeout=30)
    step("③ 重置 WinHTTP 代理", rc == 0, (out or "").strip()[:120] or "已重置")

    # ④ 重新注册更新组件 DLL
    reg_ok = reg_fail = 0
    for dll in _WU_REPAIR_DLLS:
        rc, _o = run(["regsvr32", "/s", dll], timeout=30)
        if rc == 0:
            reg_ok += 1
        else:
            reg_fail += 1
    step("④ 重新注册更新组件 DLL", reg_fail == 0,
         "成功 %d / 失败 %d" % (reg_ok, reg_fail))

    # ⑤ 恢复被禁用的服务为手动 + 启动（不动用户正常的 auto 配置）
    started = {}
    for svc in _WU_REPAIR_SVCS:
        try:
            if _svc_start(svc) == 4:          # 只有 disabled 才改回 manual
                set_service(svc, "manual")
            ok, _n = set_service(svc, "start")
        except Exception:
            ok = False
        started[svc] = ok
    step("⑤ 恢复并启动更新服务", any(started.values()),
         "、".join("%s%s" % (s, "✓" if ok else "✗") for s, ok in started.items()))

    # ⑥ 回读：SoftwareDistribution 是否已重建（服务启动后通常会自动重建）
    sd = os.path.join(win, "SoftwareDistribution")
    rebuilt = os.path.isdir(sd)
    step("⑥ 回读验证", True,
         "SoftwareDistribution %s；建议重启后再检查更新"
         % ("已重建" if rebuilt else "尚未重建（重启后自动重建）"))

    res["ok"] = all(s["ok"] for s in res["steps"])
    res["note"] = ("Windows 更新组件已重置，建议重启电脑后再检查更新。"
                   if res["ok"] else "部分步骤未完全成功，详见上方各步结果。")
    return res


def win_sfc_scan():
    """SFC 系统文件检查与修复（sfc /scannow）。长任务（2~10 分钟），需管理员。"""
    res = {"ok": False, "note": "", "tail": ""}
    if not is_admin():
        res["note"] = "需要管理员权限（请以管理员身份重新运行）"
        return res
    try:
        r = subprocess.run(["sfc", "/scannow"], capture_output=True, text=True,
                           encoding="mbcs", errors="replace", timeout=3600,
                           creationflags=0x08000000)
        txt = ((r.stdout or "") + (r.stderr or "")).strip()
        res["tail"] = txt[-900:]
        res["ok"] = (r.returncode == 0)
        res["note"] = ("系统文件扫描完成（详见输出）" if res["ok"]
                       else "SFC 返回码 %d" % r.returncode)
    except subprocess.TimeoutExpired:
        res["note"] = "SFC 扫描超时（可重启后再单独跑一次）"
    except Exception as e:
        res["note"] = "SFC 执行失败：%s" % e
    return res


def win_dism_restore():
    """DISM 组件存储修复（DISM /Online /Cleanup-Image /RestoreHealth）。长任务，需管理员。
    需要联网（从 Windows Update 拉取完好组件），网络慢时可能很久。"""
    res = {"ok": False, "note": "", "tail": ""}
    if not is_admin():
        res["note"] = "需要管理员权限（请以管理员身份重新运行）"
        return res
    try:
        r = subprocess.run(["Dism", "/Online", "/Cleanup-Image", "/RestoreHealth"],
                           capture_output=True, text=True, encoding="mbcs",
                           errors="replace", timeout=3600, creationflags=0x08000000)
        txt = ((r.stdout or "") + (r.stderr or "")).strip()
        res["tail"] = txt[-900:]
        res["ok"] = (r.returncode == 0)
        res["note"] = ("组件存储修复完成" if res["ok"]
                       else "DISM 返回码 %d" % r.returncode)
    except subprocess.TimeoutExpired:
        res["note"] = "DISM 修复超时（组件损坏严重或网络慢时常见，可重试）"
    except Exception as e:
        res["note"] = "DISM 执行失败：%s" % e
    return res


# ============================================================================
# 驱动卸载（通用 + NVIDIA 深度卸载）
#
# 安全铁律（QA 会重点查）：
#   ① 绝不 `pnputil /delete-driver ... /force`；
#   ② service_delete 绝不触碰 CRITICAL_SERVICES 或非 nv* 服务；
#   ③ 注册表 UpperFilters/LowerFilters 只删 nv* 值、不删键；
#   ④ 目录清理只走模板白名单，绝不接收任意路径；
#   ⑤ 任何删除前必有备份（.reg / export-driver / Export-ScheduledTask），
#      备份失败则跳过删除；
#   ⑥ service_delete / task_delete 删后必回读复核。
# ============================================================================








def nv_vendors():
    """列出支持的厂商：`[{id, label}]`，给页面厂商下拉用。"""
    return [{"id": vid, "label": (tpl.get("label") or vid)}
            for vid, tpl in VENDOR_TEMPLATES.items()]


def _nv_driver_items(vendor="nvidia"):
    """厂商驱动包 = published 是 oem*.inf 且命中 driver 模板。

    ⚠️ 收件箱自带的 `nv_dispi.inf`（published 非 oem）绝不纳入 —— 它是系统
    自带驱动，删了会造成显示异常。

    AMD/Intel 的 provider 会命中大量 System / Extension 类 chipset 驱动，
    模板声明 `driver.class_guids` 时只放显示类通过（nvidia 无此字段，保持现状）。
    """
    from services import drivers as D
    tpl = _nv_tmpl(vendor)
    out = []
    for d in D.enum_drivers():
        pn = str(d.get("published") or "").lower()
        if pn.startswith("oem") and pn.endswith(".inf") and D.driver_match(d, tpl):
            class_guids = ((tpl.get("driver") or {}).get("class_guids") or ())
            if class_guids and not D.driver_class_match(d, class_guids):
                continue
            out.append(d)
    return out








# ---------------------------------------------------------------------------
# A. 通用驱动卸载（保守）
# ---------------------------------------------------------------------------
def driver_packages():
    """枚举 + 分类第三方 / 系统内置驱动。

    返回 `[{published, original, provider, class_name, version, signer,
    third_party, vendor}]`；`third_party=True` 表示 published 形如 oem*.inf
    （可卸载），否则系统内置（只读禁勾选）。
    """
    from services import drivers as D
    out = []
    for d in D.enum_drivers():
        pn = str(d.get("published") or "")
        third = bool(pn.lower().startswith("oem") and pn.lower().endswith(".inf"))
        vendor = ""
        for vid, tpl in VENDOR_TEMPLATES.items():
            if D.driver_match(d, tpl):
                vendor = tpl.get("label") or vid
                break
        out.append({"published": pn,
                    "original": d.get("original") or "",
                    "provider": d.get("provider") or "",
                    "class_name": d.get("class_name") or "",
                    "class_guid": d.get("class_guid") or "",
                    "version": d.get("version") or "",
                    "signer": d.get("signer") or "",
                    "third_party": third,
                    "vendor": vendor})
    return out








# ---------------------------------------------------------------------------
# B. NVIDIA 检测 / 模板 / 安全闸
# ---------------------------------------------------------------------------
def service_exists(name):
    """服务是否仍存在：用注册表 `SYSTEM\\CurrentControlSet\\Services\\<name>`
    是否存在判定（**不用 `sc query`** —— 它被安全策略拦时恒假阴性）。
    """
    if not name:
        return False
    return _key_exists("HKLM", r"SYSTEM\CurrentControlSet\Services\%s" % name)


def nv_services_list(vendor="nvidia"):
    """列出厂商服务名：`services.prefix` 前缀 + `services.names` 显式名单
    （仍受 CRITICAL_SERVICES + 模板 blocklist 两闸）。"""
    tpl = _nv_tmpl(vendor)
    svc = tpl.get("services") or {}
    prefixes = tuple(str(x).lower() for x in (svc.get("prefix") or ()))
    names = {str(x).lower() for x in (svc.get("names") or ())}
    block = {str(x).lower() for x in (tpl.get("blocklist_services") or ())}
    out = []
    for name in _subkeys("HKLM", r"SYSTEM\CurrentControlSet\Services"):
        low = name.lower()
        if block and low in block:
            continue
        if low in CRITICAL_SERVICES:
            continue
        if low in names or (prefixes and low.startswith(prefixes)):
            out.append(name)
    out.sort()
    return out


def _nv_task_kw_hit(text, kws):
    """文本是否命中任一关键词（词边界：kw 前后不能紧跟小写字母）。

    计划任务与配套软件共用；避免 ati/arc/intel/amd 这类短词误伤
    comparative / native / search / intelligence / corporation。
    """
    low = (text or "").lower()
    for kw in (kws or ()):
        kw = str(kw).lower()
        if kw and re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(kw), low):
            return True
    return False


def nv_tasks_list(vendor="nvidia"):
    """列出厂商相关计划任务：`tasks.names` 显式名单（叶名逐项相等，先判）
    + `tasks.keywords` 词边界匹配；排除 `\\Microsoft\\` 开头的系统任务。"""
    tpl = _nv_tmpl(vendor)
    tasks = tpl.get("tasks") or {}
    names = {str(x).lower() for x in (tasks.get("names") or ())}
    kws = tuple(str(x).lower() for x in (tasks.get("keywords") or ()))
    out = []
    for path, name in _task_list_raw():
        if not name or name.lower().startswith("microsoft\\"):
            continue
        full = path + name
        if full.lower().startswith("\\microsoft\\"):
            continue
        leaf = str(name).lower()
        if names and leaf in names:
            out.append(full)
            continue
        if _nv_task_kw_hit(name + " " + full, kws):
            out.append(full)
    out.sort()
    return out


def _nv_filter_values(vendor="nvidia"):
    """读显示类 UpperFilters / LowerFilters 里的 nv* 条目（只读）。"""
    tpl = _nv_tmpl(vendor)
    reg = tpl.get("registry") or {}
    fk = reg.get("filter_key") or ""
    prefixes = tuple(str(x).lower() for x in reg.get("filter_prefix") or ())
    out = []
    for value in ("UpperFilters", "LowerFilters"):
        nv_entries = [e for e in _reg_multi_read("HKLM", fk, value)
                      if any(e.lower().startswith(p) for p in prefixes)]
        if nv_entries:
            out.append({"value": value, "nv_entries": nv_entries})
    return out


def nv_companion_list(vendor="nvidia"):
    """列出厂商配套软件；`exclude_kw` 整项剔除、`optional_kw` 打 `optional` 标记。

    ⚠️ 关键词用**词边界**匹配：AMD 的 `ati` 若做子串匹配会命中
    "Corporation"（a-ti-on），导致几乎每个大厂软件都被误判成 AMD。
    """
    tpl = _nv_tmpl(vendor)
    comp = tpl.get("companion") or {}
    name_kw = tuple(str(x).lower() for x in comp.get("name_kw") or ())
    pub_kw = tuple(str(x).lower() for x in comp.get("publisher_kw") or ())
    exclude_kw = tuple(str(x).lower() for x in comp.get("exclude_kw") or ())
    optional_kw = tuple(str(x).lower() for x in comp.get("optional_kw") or ())
    dev_pub_kw = tuple(str(x).lower() for x in comp.get("devtools_pub_kw") or ())
    dev_name_kw = tuple(str(x).lower() for x in comp.get("devtools_name_kw") or ())
    out = []
    for it in list_software(force=False):
        nm = str(it.get("name") or "").lower()
        pub = str(it.get("publisher") or "").lower()
        blob = nm + " " + pub
        if _nv_task_kw_hit(blob, exclude_kw):
            continue
        # 开发工具（如 CUDA 全家桶）：publisher 命中厂商 AND 名字命中开发工具关键词，
        # 双条件 → optional（默认不勾选，用户可勾选一并卸载）。放在正常配套之前判断，
        # 避免被 name_kw 误归入必选项。
        if dev_pub_kw and _nv_task_kw_hit(pub, dev_pub_kw) \
                and _nv_task_kw_hit(nm, dev_name_kw):
            it = dict(it)
            it["optional"] = True
            out.append(it)
            continue
        if _nv_task_kw_hit(nm, name_kw) or _nv_task_kw_hit(pub, pub_kw):
            it = dict(it)
            it["optional"] = bool(_nv_task_kw_hit(blob, optional_kw))
            out.append(it)
    return out


def _nv_detect(vendor="nvidia"):
    """只读检测厂商残留（6 组），返回 `(detect, found, groups)`。"""
    tpl = _nv_tmpl(vendor)
    label = _nv_label(vendor)
    drv_hits = _nv_driver_items(vendor)
    services = nv_services_list(vendor)
    reg = tpl.get("registry") or {}
    reg_soft_hklm = [p for p in (reg.get("soft_hklm") or ()) if _key_exists("HKLM", p)]
    reg_soft_hkcu = [p for p in (reg.get("soft_hkcu") or ()) if _key_exists("HKCU", p)]
    filters = _nv_filter_values(vendor)
    reg_values = list(reg.get("values") or ())
    dirs = [p for p in (tpl.get("dirs") or ()) if os.path.isdir(os.path.expandvars(p))]
    tasks = nv_tasks_list(vendor)
    companion = nv_companion_list(vendor)

    detect = {
        "drivers": drv_hits,
        "services": services,
        "reg_soft_hklm": reg_soft_hklm,
        "reg_soft_hkcu": reg_soft_hkcu,
        "filters": filters,
        "reg_values": reg_values,
        "dirs": dirs,
        "tasks": tasks,
        "companion": companion,
    }
    found = bool(drv_hits or services or reg_soft_hklm or reg_soft_hkcu
                 or filters or dirs or tasks or companion)
    groups = [
        {"id": "drv_pkg", "name": "驱动包（oem*.inf）", "count": len(drv_hits),
         "detail": "pnputil /delete-driver 前先 export-driver 备份"},
        {"id": "services", "name": "%s 服务" % label, "count": len(services),
         "detail": "stop → 禁用 → 删除，删前 .reg 备份、删后回读"},
        {"id": "registry", "name": "注册表项",
         "count": len(reg_soft_hklm) + len(reg_soft_hkcu) + len(filters) + len(reg_values),
         "detail": "服务键 / SOFTWARE 项 / 显示类过滤器值 / 声明注册表值（只删值）"},
        {"id": "dirs", "name": "残留目录", "count": len(dirs),
         "detail": "回收站式删除，仅模板白名单目录"},
        {"id": "tasks", "name": "计划任务", "count": len(tasks),
         "detail": "Export-ScheduledTask 备份 → Unregister → 回读"},
        {"id": "companion", "name": "配套软件", "count": len(companion),
         "detail": "%s 配套软件（可选默认不卸）" % label},
    ]
    return detect, found, groups


def nv_components(vendor="nvidia"):
    """只读检测厂商残留，返回 `{vendor, label, warning, found, detect, groups}`。"""
    tpl = _nv_tmpl(vendor)
    detect, found, groups = _nv_detect(vendor)
    return {"vendor": vendor, "label": _nv_label(vendor),
            "warning": tpl.get("warning") or "",
            "found": found, "detect": detect, "groups": groups}


def nv_driver_backup(vendor="nvidia", on_each=None):
    """备份**全部**厂商驱动包（export-driver 到 BK_DRIVERS）。不可跳过。"""
    label = _nv_label(vendor)
    items = _nv_driver_items(vendor)
    if not items:
        return {"ok": True, "done": 0, "failed": [], "msg": "没有找到 %s 驱动包" % label}
    if not is_admin():
        return {"ok": False, "done": 0, "failed": [d["published"] for d in items],
                "msg": "需要管理员权限"}
    done, failed = [], []
    for i, d in enumerate(items, 1):
        r = driver_package_backup(d["published"])
        (done if r.get("ok") else failed).append(d["published"])
        if on_each is not None:
            try:
                on_each(i, len(items), d["published"], r)
            except Exception:
                pass
    return {"ok": not failed, "done": len(done), "failed": failed,
            "msg": "已备份 %d 个 %s 驱动包，失败 %d 个" % (len(done), label, len(failed))}


def _nv_ar_snapshot_path(vendor="nvidia"):
    return os.path.join(DATA, "nv_autoreinstall_%s.json" % vendor)




def nv_reinstall_state(vendor="nvidia"):
    """读当前「自动重装」开关状态。返回 `{exists, value, blocked, msg}`。"""
    tpl = _nv_tmpl(vendor)
    ar = tpl.get("auto_reinstall") or {}
    path = ar.get("path") or r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\DriverSearching"
    value = ar.get("value") or "SearchOrderConfig"
    off = int(ar.get("off", 0))
    exists, _typ, data = reg_read(path, value)
    blocked = bool(exists and data == off)
    return {"exists": exists, "value": data, "blocked": blocked,
            "msg": ("当前已阻止自动重装" if blocked
                    else ("当前未阻止自动重装" if not exists else "当前值：%s" % data))}


# ---------------------------------------------------------------------------
# C. NVIDIA 深度清理
# ---------------------------------------------------------------------------
def _svc_allowed(name):
    """service_delete 只允许删除厂商模板声明的服务（前缀 + names 显式名单）。

    这是**独立**于调用方 `nv_services_list` 的第二道闸 —— 即使未来某个调用点
    传错了名字，非模板服务也会在这里被拒，绝不发出 sc 命令。
    """
    low = str(name or "").lower()
    if not low:
        return False
    for tpl in VENDOR_TEMPLATES.values():
        svc = tpl.get("services") or {}
        prefixes = svc.get("prefix") or ()
        names = {str(x).lower() for x in (svc.get("names") or ())}
        if low in names or any(low.startswith(str(p).lower()) for p in prefixes):
            return True
    return False


def service_delete(name):
    """停止 → 禁用 → 删除一个服务，删前 .reg 备份、删后回读复核。

    两道安全闸：① 绝不触碰 CRITICAL_SERVICES；② 非厂商模板服务一律拒绝
    —— 不依赖调用方过滤。
    """
    if not name:
        return {"ok": False, "name": name, "note": "服务名为空", "manual_cmd": ""}
    low = str(name).lower()
    if low in CRITICAL_SERVICES:
        return {"ok": False, "name": name, "note": "关键系统服务，禁止删除", "manual_cmd": ""}
    if not _svc_allowed(name):
        return {"ok": False, "name": name, "note": "非厂商模板服务，已拦截", "manual_cmd": ""}
    if not is_admin():
        return {"ok": False, "name": name, "note": "需要管理员权限", "manual_cmd": ""}
    sub = r"SYSTEM\CurrentControlSet\Services\%s" % name
    if not _key_exists("HKLM", sub):
        return {"ok": True, "name": name, "note": "服务已不存在", "manual_cmd": ""}
    stamp = time.strftime("%Y%m%d_%H%M%S")
    bk = _reg_backup("HKLM", sub, stamp)
    if not bk:
        return {"ok": False, "name": name, "note": "备份失败，未删除（安全起见跳过）",
                "manual_cmd": "sc delete %s" % name}
    run(["sc", "stop", name])
    run(["sc", "config", name, "start=", "disabled"])
    run(["sc", "delete", name])
    if not service_exists(name):
        return {"ok": True, "name": name,
                "note": "已删除（.reg 备份 %s）" % os.path.basename(bk), "manual_cmd": ""}
    return {"ok": False, "name": name, "note": "删除后服务仍存在",
            "manual_cmd": "sc delete %s" % name}


def task_delete(full_name):
    """删除一个计划任务：Export-ScheduledTask 备份 → Unregister → 回读复核。

    ⚠️ 全程走 PowerShell（schtasks 被安全策略拦，rc 恒 2）。
    """
    path, tname = _task_split(full_name)
    manual = "Unregister-ScheduledTask -TaskName '%s' -TaskPath '%s' -Confirm:$false" % (
        tname.replace("'", "''"), path.replace("'", "''"))
    if not tname:
        return {"ok": False, "name": full_name, "note": "任务名无效", "manual_cmd": ""}
    if not is_admin():
        return {"ok": False, "name": full_name, "note": "需要管理员权限", "manual_cmd": manual}
    if not _task_exists(full_name):
        return {"ok": True, "name": full_name, "note": "任务已不存在", "manual_cmd": ""}
    stamp = time.strftime("%Y%m%d_%H%M%S")
    safe = re.sub(r"[^0-9A-Za-z_.-]+", "_", full_name)[:80] or "task"
    bkdir = os.path.join(BK_REGISTRY, "tasks")
    try:
        os.makedirs(bkdir, exist_ok=True)
    except OSError as e:
        return {"ok": False, "name": full_name, "note": "备份目录创建失败：%s" % e,
                "manual_cmd": manual}
    xml = os.path.join(bkdir, "%s_%s.xml" % (stamp, safe))
    st, why = _rp_run(
        "$ErrorActionPreference='Stop';"
        "try { Export-ScheduledTask -TaskName '%s' -TaskPath '%s' "
        "-ErrorAction Stop | Out-File -Encoding utf8 '%s'; '%s' } "
        "catch { '%s' + $_.Exception.Message }"
        % (tname.replace("'", "''"), path.replace("'", "''"),
           xml.replace("'", "''"), _SRP_OK, _SRP_ERR))
    if st != "ok" or not os.path.exists(xml):
        return {"ok": False, "name": full_name,
                "note": "备份失败，未删除（%s）" % (why or "未生成 XML"), "manual_cmd": manual}
    st2, why2 = _rp_run(
        "$ErrorActionPreference='Stop';"
        "try { Unregister-ScheduledTask -TaskName '%s' -TaskPath '%s' "
        "-Confirm:$false -ErrorAction Stop; '%s' } "
        "catch { '%s' + $_.Exception.Message }"
        % (tname.replace("'", "''"), path.replace("'", "''"), _SRP_OK, _SRP_ERR))
    if _task_exists(full_name):
        return {"ok": False, "name": full_name, "note": "删除后任务仍存在（%s）" % (why2 or ""),
                "manual_cmd": manual}
    return {"ok": True, "name": full_name, "note": "已删除（XML 备份 %s）" % os.path.basename(xml),
            "manual_cmd": ""}












def nv_deepclean_run(selection, on_each=None, vendor="nvidia", should_stop=None,
                     companion_keys=None):
    """厂商深度卸载（DDU 式）。

    编排顺序固定：**步骤0 无条件备份全部厂商驱动包** → 服务 → 驱动包 → 注册表
    → 目录 → 计划任务 → 配套软件。`selection` 为要执行的分组 id 集合/列表；
    `companion_keys` 透传给第 6 步，只卸载勾选的配套软件。
    """
    if not is_admin():
        return [{"id": "", "ok": False, "note": "需要管理员权限", "manual_cmd": ""}]
    label = _nv_label(vendor)
    sel = set(selection or ())
    results = []

    def emit(gid, ok, note, manual):
        results.append({"id": gid, "ok": ok, "note": note, "manual_cmd": manual})
        if on_each is not None:
            try:
                on_each(gid, ok, note, manual)
            except Exception:
                pass

    # 步骤 0：无条件备份全部厂商驱动包（不可跳过）
    b = nv_driver_backup(vendor)
    backup_failed = set(b.get("failed") or [])
    emit("nv_backup", b.get("ok"), "备份全部 %s 驱动包：%s" % (label, b.get("msg")), "")

    # 1 服务
    if "services" in sel:
        svcs = nv_services_list(vendor)
        notes, allok, manuals = [], True, []
        for name in svcs:
            r = service_delete(name)
            allok = allok and r.get("ok")
            notes.append("%s：%s" % (name, r.get("note")))
            if r.get("manual_cmd"):
                manuals.append(r.get("manual_cmd"))
        emit("services", allok, "；".join(notes) or "无 %s 服务" % label, "；".join(manuals[:5]))

    # 2 驱动包（备份失败的驱动包一律跳过删除 —— 与通用路径 deepclean_run 一致）
    if "drv_pkg" in sel:
        items = _nv_driver_items(vendor)
        notes, allok, manuals = [], True, []
        for d in items:
            pn = d["published"]
            if pn in backup_failed:
                allok = False
                notes.append("%s：备份失败，跳过删除" % pn)
                continue
            r = driver_package_delete(pn)
            allok = allok and r.get("ok")
            notes.append("%s：%s" % (pn, r.get("msg")))
            if r.get("manual_cmd"):
                manuals.append(r.get("manual_cmd"))
        emit("drv_pkg", allok, "；".join(notes) or "无 %s 驱动包" % label,
             "；".join(manuals[:5]))

    # 3 注册表（服务键 + SOFTWARE 键 + 显示类过滤器值 + 声明注册表值）
    if "registry" in sel:
        reg_results = nv_reg_clean(vendor)
        flt_results = nv_filter_clean(vendor)
        val_results = nv_reg_values_clean(vendor)
        all_results = reg_results + flt_results + val_results
        allok = all(r.get("ok") for r in all_results) if all_results else True
        notes = ["注册表 %d 项" % len(reg_results), "过滤器 %d 项" % len(flt_results),
                 "注册表值 %d 项" % len(val_results)]
        manuals = [r.get("manual_cmd") for r in all_results if r.get("manual_cmd")]
        emit("registry", allok, "；".join(notes), "；".join(manuals[:5]))

    # 4 目录
    if "dirs" in sel:
        dir_results = nv_dirs_clean(vendor)
        allok = all(r.get("ok") for r in dir_results) if dir_results else True
        manuals = [r.get("manual_cmd") for r in dir_results if r.get("manual_cmd")]
        emit("dirs", allok, "已处理 %d 个目录" % len(dir_results), "；".join(manuals[:5]))

    # 5 计划任务
    if "tasks" in sel:
        tasks = nv_tasks_list(vendor)
        notes, allok, manuals = [], True, []
        for full in tasks:
            r = task_delete(full)
            allok = allok and r.get("ok")
            notes.append("%s：%s" % (full, r.get("note")))
            if r.get("manual_cmd"):
                manuals.append(r.get("manual_cmd"))
        emit("tasks", allok, "；".join(notes) or "无 %s 计划任务" % label,
             "；".join(manuals[:5]))

    # 6 配套软件（只卸勾选的 companion_keys）
    if "companion" in sel:
        comp_results = nv_companion_clean(vendor, should_stop=should_stop,
                                          only=companion_keys)
        allok = all(r.get("ok") for r in comp_results) if comp_results else True
        manuals = [r.get("manual_cmd") for r in comp_results if r.get("manual_cmd")]
        notes = "；".join("%s：%s" % (r.get("name"), r.get("note")) for r in comp_results)
        emit("companion", allok, notes or "无 %s 配套软件" % label, "；".join(manuals[:5]))

    return results


def nv_verify(vendor="nvidia"):
    """净空验证（只读）：重新检测 6 组残留 + 自动重装开关状态。"""
    label = _nv_label(vendor)
    detect, found, _g = _nv_detect(vendor)
    return {"vendor": vendor, "found": found, "leftover": detect,
            "auto_reinstall": nv_reinstall_state(vendor),
            "msg": "仍有 %s 残留" % label if found else "未发现 %s 残留" % label}







# ---------------- 工具箱自身缓存清理（设置页） ----------------
def _cache_targets():
    """工具箱自己的缓存白名单（只列可再生的缓存；不含 config/backup/state 其它文件）。"""
    return [
        {"id": "log", "name": "运行日志", "kind": "dir", "path": LOG_DIR,
         "note": "操作 / 运行 / 启动 / 更新日志与 crash.log"},
        {"id": "diag", "name": "诊断包", "kind": "dir",
         "path": os.path.join(DATA_ROOT, "diag"), "note": "导出诊断包生成的 zip"},
        {"id": "reports", "name": "导出报告", "kind": "dir",
         "path": os.path.join(DATA_ROOT, "reports"), "note": "导出的 HTML / Markdown 报告"},
        {"id": "net_quality", "name": "网络质量历史", "kind": "file",
         "path": os.path.join(DATA_ROOT, "net_quality.json"), "note": "链路质量采样历史"},
        {"id": "battery_history", "name": "电池历史", "kind": "file",
         "path": os.path.join(DATA_ROOT, "battery_history.json"), "note": "电池采样历史"},
        {"id": "smart_history", "name": "磁盘健康历史", "kind": "file",
         "path": os.path.join(DATA_ROOT, "smart_history.json"), "note": "SMART 采样历史"},
        {"id": "disk_health", "name": "磁盘健康度曲线", "kind": "file", "path": DISK_HIST,
         "note": "state\\disk_health.json 采样点"},
        {"id": "trend", "name": "历史趋势采样", "kind": "file",
         "path": os.path.join(DATA_ROOT, "state", "trend.jsonl"),
         "note": "state\\trend.jsonl 每分钟 CPU/内存/磁盘采样"},
    ]


def _path_size(p):
    """返回 (bytes, files)；不存在 → (0, 0)。"""
    if os.path.isfile(p):
        try:
            return os.path.getsize(p), 1
        except OSError:
            return 0, 0
    if not os.path.isdir(p):
        return 0, 0
    total = n = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
                n += 1
            except OSError:
                pass
    return total, n


def cache_scan():
    """扫描工具箱自身缓存 → {ok, items:[{id,name,kind,path,note,exists,size,files}], total, root}。"""
    items, total = [], 0
    for t in _cache_targets():
        p = t["path"]
        exists = os.path.isdir(p) if t["kind"] == "dir" else os.path.isfile(p)
        size, files = _path_size(p) if exists else (0, 0)
        d = dict(t)
        d.update(exists=exists, size=size, files=files)
        if exists:
            total += size
        items.append(d)
    return {"ok": True, "items": items, "total": total, "root": DATA_ROOT}


def _rm_cache_path(p):
    """递归删除缓存目录/文件；返回 (freed_bytes, failed:[str])。只读文件先清属性。"""
    freed, failed = 0, []
    if os.path.isfile(p) or os.path.islink(p):
        try:
            sz = os.path.getsize(p)
        except OSError:
            sz = 0
        try:
            os.chmod(p, 0o666)
        except OSError:
            pass
        try:
            os.remove(p)
            freed += sz
        except OSError as e:
            failed.append("%s（%s）" % (p, e))
        return freed, failed
    for root, dirs, files in os.walk(p, topdown=False):
        for f in files:
            fp = os.path.join(root, f)
            try:
                sz = os.path.getsize(fp)
            except OSError:
                sz = 0
            try:
                os.chmod(fp, 0o666)
            except OSError:
                pass
            try:
                os.remove(fp)
                freed += sz
            except OSError as e:
                failed.append("%s（%s）" % (fp, e))
        for d in dirs:
            try:
                os.rmdir(os.path.join(root, d))
            except OSError:
                pass
    try:
        os.rmdir(p)
    except OSError:
        pass
    return freed, failed


def cache_clean(ids=None):
    """清除工具箱自身缓存（整目录 / 整文件删除）。只允许白名单且位于 DATA_ROOT 内。

    返回 {ok, removed:[id...], failed:[...], freed}。
    """
    targets = _cache_targets()
    known = {t["id"] for t in targets}
    want = [i for i in (ids or []) if i in known] if ids else [t["id"] for t in targets]
    root_abs = os.path.abspath(DATA_ROOT)
    removed, failed, freed = [], [], 0
    for t in targets:
        if t["id"] not in want:
            continue
        p = os.path.abspath(t["path"])
        try:
            inside = os.path.commonpath([root_abs, p]) == root_abs
        except ValueError:
            inside = False
        if not inside:
            failed.append("%s：路径不在数据目录内，已拒绝" % t["name"])
            continue
        if t["kind"] == "dir":
            if not os.path.isdir(p):
                continue
        elif not os.path.isfile(p):
            continue
        _size, _files = _path_size(p)
        fr, fails = _rm_cache_path(p)
        freed += fr
        if os.path.exists(p):
            if fails:
                failed.append("%s：%s" % (t["name"], "；".join(fails[:3])))
            else:
                failed.append("%s：仍存在（可能被占用）" % t["name"])
        else:
            removed.append(t["id"])
    try:
        invalidate_software_cache()
    except Exception:
        pass
    return {"ok": not failed, "removed": removed, "failed": failed, "freed": freed}


# ---------------- 诊断包导出（R11） ----------------
def export_diag_pack(out_path=None):
    """打包诊断信息为 zip：manifest + 全部日志（三分类 + crash）+ 配置摘要。
    不包含任何用户文件。返回 {"ok", "path", "size", "msg"}。"""
    import platform
    import zipfile
    try:
        from version import APP_VER as _V
    except Exception:
        _V = "?"
    if not out_path:
        d = os.path.join(DATA_ROOT, "diag")
        try:
            os.makedirs(d, exist_ok=True)
        except OSError as e:
            return {"ok": False, "path": "", "size": 0, "msg": "创建目录失败：%s" % e}
        out_path = os.path.join(d, "诊断包_%s.zip" % time.strftime("%Y%m%d_%H%M%S"))
    n_logs = 0
    try:
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
            man = [
                "WinToolbox 诊断包",
                "生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
                "版本：%s" % _V,
                "系统：%s" % platform.platform(),
                "Python：%s" % sys.version.replace("\n", " "),
                "CPU 核数：%s" % (os.cpu_count() or "?"),
                "数据目录：%s" % DATA_ROOT,
            ]
            z.writestr("manifest.txt", "\n".join(man) + "\n")
            if os.path.isdir(LOG_DIR):
                for f in sorted(os.listdir(LOG_DIR)):
                    if f.lower().endswith(".log"):
                        full = os.path.join(LOG_DIR, f)
                        try:
                            with open(full, "rb") as fh:
                                z.writestr("logs/" + f, fh.read(2 * 1024 * 1024))
                            n_logs += 1
                        except OSError:
                            pass
            cfg = os.path.join(CFG_DIR, "settings.json")
            if os.path.isfile(cfg):
                try:
                    with open(cfg, "r", encoding="utf-8") as fh:
                        d = json.load(fh)
                    if isinstance(d, dict):
                        safe = {k: v for k, v in d.items()
                                if isinstance(v, (bool, int, float))
                                or k in ("theme", "accent", "close_action")}
                        z.writestr("settings_summary.json",
                                   json.dumps(safe, ensure_ascii=False, indent=1))
                except (OSError, ValueError):
                    pass
            crash = os.path.join(LOG_DIR, "crash.log")
            if os.path.isfile(crash):
                try:
                    z.writestr("crash_info.txt", "crash.log 大小：%d 字节\n"
                               % os.path.getsize(crash))
                except OSError:
                    pass
    except OSError as e:
        return {"ok": False, "path": "", "size": 0, "msg": "打包失败：%s" % e}
    try:
        size = os.path.getsize(out_path)
    except OSError:
        size = 0
    return {"ok": True, "path": out_path, "size": size, "n_logs": n_logs,
            "msg": "已导出诊断包（%d 个日志）：%s" % (n_logs, out_path)}


if __name__ == "__main__":
    # 主入口已随拆分迁到 app.py（portable.spec 打包的也是 app.py）；server.py 只是
    # 服务端模块，直接 `python server.py` 不会启动软件，故只提示不启动。
    print("WinToolbox 主入口是 app.py：请运行 python app.py（或双击 启动.bat）")
