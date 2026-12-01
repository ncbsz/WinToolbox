# -*- coding: utf-8 -*-
"""一键体检的**纯函数**层（不碰系统、不碰注册表，只算分与拼报告）。

体检的采集/修复都住在 `server.py`；这里只放「给定 checks 算分数/等级」和
「把结果转成文本 / Markdown 报告」这类可单测的纯逻辑。
"""

_SEV_ORDER = {"high": 3, "mid": 2, "low": 1}


def score_health(checks):
    """按 6 类检查的扣分算总分与等级。

    返回 `(score: int, grade: str)`。`checks` 是 `health_scan` 返回的
    `checks` 列表，每项含 `deduct`（该类的最终扣分，已按 severity 折算）。
    """
    loss = 0
    for c in checks or []:
        try:
            loss += int(c.get("deduct") or 0)
        except (TypeError, ValueError):
            pass
    score = max(0, min(100, 100 - loss))
    if score >= 90:
        grade = "优秀"
    elif score >= 75:
        grade = "良好"
    elif score >= 60:
        grade = "一般"
    else:
        grade = "较差"
    return score, grade


_SEV_TEXT = {"high": "高危", "mid": "警告", "low": "提示"}


def _issue_lines(issues):
    out = []
    for it in issues or []:
        sev = _SEV_TEXT.get(it.get("severity"), it.get("severity") or "提示")
        out.append("[%s] %s（-%d）%s"
                   % (sev, it.get("name"), int(it.get("deduct") or 0),
                      it.get("detail") or ""))
    return out


def health_report_text(result):
    """把体检结果转成纯文本报告。"""
    r = result or {}
    lines = []
    lines.append("一键体检报告")
    lines.append("总分：%d 分（%s），耗时 %s 秒"
                 % (int(r.get("score") or 0), r.get("grade") or "-",
                    r.get("time") or "-"))
    issues = r.get("issues") or []
    if not issues:
        lines.append("结论：未发现明显问题。")
    else:
        lines.append("共发现 %d 个问题：" % len(issues))
        lines.extend("  " + s for s in _issue_lines(issues))
    lines.append("")
    lines.append("分类明细：")
    for c in r.get("checks") or []:
        mark = "✓" if c.get("ok") else "✗"
        lines.append("  %s %s（%s）" % (mark, c.get("name"), c.get("detail") or ""))
    return "\n".join(lines)


def health_report_md(result):
    """把体检结果转成 Markdown 报告。"""
    r = result or {}
    lines = ["# 一键体检报告", ""]
    lines.append("- 总分：**%d 分（%s）**，耗时 %s 秒"
                 % (int(r.get("score") or 0), r.get("grade") or "-",
                    r.get("time") or "-"))
    issues = r.get("issues") or []
    lines.append("")
    if not issues:
        lines.append("> 结论：未发现明显问题。")
    else:
        lines.append("## 问题清单（%d 项）" % len(issues))
        lines.append("")
        for it in issues:
            sev = _SEV_TEXT.get(it.get("severity"), "提示")
            lines.append("- **[%s] %s**（-%d）：%s"
                         % (sev, it.get("name"), int(it.get("deduct") or 0),
                            it.get("detail") or ""))
    lines.append("")
    lines.append("## 分类明细")
    lines.append("")
    lines.append("| 分类 | 状态 | 详情 |")
    lines.append("| --- | --- | --- |")
    for c in r.get("checks") or []:
        lines.append("| %s | %s | %s |"
                     % (c.get("name"),
                        "正常" if c.get("ok") else "异常",
                        (c.get("detail") or "").replace("|", "\\|")))
    return "\n".join(lines)
