"""Read-only board over the research ledger. Every trial, in ledger order, with no filters."""
from collections import Counter
from html import escape
import json
from pathlib import Path
import sqlite3

STYLE = """
body{font:14px/1.5 system-ui,sans-serif;margin:2rem auto;max-width:76rem;padding:0 1rem;color:#1f2328}
table{border-collapse:collapse;width:100%;margin:.5rem 0 2rem}
th,td{border:1px solid #d0d7de;padding:.3rem .5rem;text-align:left;vertical-align:top}
th{background:#f6f8fa}code,pre{font:12px ui-monospace,monospace;word-break:break-all;white-space:pre-wrap}
section{border-top:1px solid #d0d7de;padding:.5rem 0}.ERROR,.INTERRUPTED,.REJECT{color:#b42318}
.RUNNING,.DEMOTE{color:#9a6700}.CANDIDATE{color:#1a7f37}
"""


def collect(path: Path) -> dict:
    """Load the whole ledger through a read-only connection. Never opens a reviewer vault."""
    try:
        db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        try:
            if db.execute("PRAGMA user_version").fetchone()[0] != 2:
                raise ValueError("Run a ledger command first to upgrade this ledger")
            specs = [dict(r) for r in db.execute(
                "SELECT id, family, body, sha256, evaluator_sha256, registered_at FROM specs ORDER BY rowid")]
            groups = [dict(r) for r in db.execute("SELECT name, max_trials, frozen FROM families ORDER BY rowid")]
            trials = [dict(r) for r in db.execute("""
                SELECT t.number, t.spec_id, s.family, t.status, t.details, t.started_at, t.finished_at,
                       t.spec_sha256, t.code_sha256, t.data_sha256, s.evaluator_sha256,
                       d.decision, d.body AS filed, d.sha256 AS decision_sha256
                FROM trials t JOIN specs s ON s.id=t.spec_id LEFT JOIN decisions d ON d.trial=t.number
                ORDER BY t.number""")]
        finally:
            db.close()
    except sqlite3.Error as exc:
        raise ValueError("Ledger unavailable") from exc
    for trial in trials:
        filed = trial.pop("filed")
        trial["reasons"] = json.loads(filed)["decision"]["reasons"] if filed else []
    for group in groups:
        own = [t for t in trials if t["family"] == group["name"]]
        group["remaining"] = group["max_trials"] - len(own)
        group["statuses"] = dict(Counter(t["status"] for t in own))
        group["decisions"] = dict(Counter(t["decision"] for t in own if t["decision"]))
    return {"families": groups, "trials": trials, "specs": specs}


def _tally(counts: dict) -> str:
    return "，".join(f'<span class="{escape(k)}">{escape(k)} {v}</span>' for k, v in sorted(counts.items())) or "无"


def _pretty(text: str | None) -> str:
    try:
        text = json.dumps(json.loads(text), ensure_ascii=False, indent=1, sort_keys=True)
    except (TypeError, ValueError):
        pass
    return escape(text or "")


def render(path: Path) -> str:
    """One static page. Same ledger, same bytes."""
    model = collect(path)
    out = ['<!doctype html>\n<html lang="zh-CN"><meta charset="utf-8"><title>研究看板</title>',
           f"<style>{STYLE}</style><h1>研究看板</h1>",
           "<p>只读页面，按账本顺序列出全部试验，不提供筛选和排序。成功、失败、中断与重试都计入额度。"
           "这里的判定只是开发期判定，终审结论不在研究账本内。时间为 UTC。</p>",
           "<h2>研究族</h2><table><tr><th>研究族</th><th>剩余 / 额度</th><th>已冻结候选</th>"
           "<th>执行状态</th><th>开发期判定</th></tr>"]
    for group in model["families"]:
        out.append(f'<tr><td>{escape(group["name"])}</td><td>{group["remaining"]} / {group["max_trials"]}</td>'
                   f'<td>{escape(group["frozen"] or "无")}</td><td>{_tally(group["statuses"])}</td>'
                   f'<td>{_tally(group["decisions"])}</td></tr>')
    out.append("</table><h2>全部试验</h2><table><tr><th>序号</th><th>实验</th><th>研究族</th><th>状态</th>"
               "<th>开发期判定</th><th>原因</th><th>开始</th><th>结束</th></tr>")
    for t in model["trials"]:
        failed = t["status"] in ("ERROR", "INTERRUPTED")
        why = t["details"] if failed else "，".join(t["reasons"])
        spec = escape(t["spec_id"])
        out.append(f'<tr id="trial-{t["number"]}"><td><a href="#evidence-{t["number"]}">{t["number"]}</a></td>'
                   f'<td><a href="#spec-{spec}">{spec}</a></td><td>{escape(t["family"] or "无")}</td>'
                   f'<td class="{escape(t["status"])}">{escape(t["status"])}</td>'
                   f'<td class="{escape(t["decision"] or "")}">{escape(t["decision"] or "无")}</td>'
                   f'<td>{escape(why or "")}</td><td>{escape(t["started_at"] or "")}</td>'
                   f'<td>{escape(t["finished_at"] or "")}</td></tr>')
    out.append("</table><h2>证据与版本</h2>")
    labels = (("spec_sha256", "规格"), ("code_sha256", "控制器代码"), ("data_sha256", "数据"),
              ("evaluator_sha256", "评测器"), ("decision_sha256", "判定归档"))
    for t in model["trials"]:
        marks = "".join(f"<tr><th>{label}</th><td><code>{escape(t[key] or '未记录')}</code></td></tr>"
                        for key, label in labels)
        out.append(f'<section id="evidence-{t["number"]}"><h3>试验 {t["number"]}</h3><table>{marks}</table>'
                   f'<details><summary>输出</summary><pre>{_pretty(t["details"])}</pre></details></section>')
    out.append("<h2>冻结规格</h2>")
    for s in model["specs"]:
        name = escape(s["id"])
        out.append(f'<section id="spec-{name}"><h3>{name}</h3><p>研究族 {escape(s["family"] or "无")}，'
                   f'登记于 {escape(s["registered_at"] or "")}，摘要 <code>{escape(s["sha256"])}</code>，'
                   f'评测器 <code>{escape(s["evaluator_sha256"] or "未记录")}</code></p>'
                   f'<pre>{_pretty(s["body"])}</pre></section>')
    return "\n".join(out) + "\n</html>\n"
