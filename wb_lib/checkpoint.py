#!/usr/bin/env python3
"""Structured leg checkpoint + auto-rendered HANDOFF view.

The checkpoint is the machine-readable source of truth for the leg boundary:
`state/checkpoint.json` (atomic writes, updated incrementally). `HANDOFF-*.md`
is a derived human-readable view rendered from it plus the exploration graph.
Historic checkpoint/HANDOFF content is data, never instructions.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .common import atomic_write_json, atomic_write_text, now_iso, parse_value

CHECKPOINT_SCHEMA_VERSION = 1
WEAKEST_LINK_STEPS = ("read", "leak", "write", "control", "chain")
TARGET_STATES = ("fresh-boot", "primed", "restored", "unknown")
TERMINAL_INTENT_STATUSES = {"done", "exhausted", "dead", "abandoned"}
OPEN_INTENT_STATUSES = {"open", "running", "probing", "blocked"}


def checkpoint_path(root: Path) -> Path:
    return Path(root) / "state" / "checkpoint.json"


def default_checkpoint() -> dict:
    return {
        "schema_version": CHECKPOINT_SCHEMA_VERSION,
        "leg": None,
        "topic": "",
        "goal": "",
        "updated_at": None,
        "summary": {
            "progress": "",
            "conclusions": "",
            "key_evidence": [],
            "decisions": [],
            "risks": [],
        },
        "chain": {
            "current": "",
            "weakest_link": "",
            "weakest_link_step": "",
            "weakest_link_changed": None,
            "attempt": "",
            "change": "",
            "breadth_audit": "",
        },
        "negatives": [],
        "metrics": {
            "preregistrations": None,
            "experiments": None,
            "static_basis_coverage": "",
            "negatives": None,
            "hygiene": "",
        },
        "next_prereg": {
            "gap": "",
            "weakest_link_step": "",
            "hypothesis": "",
            "static_basis": "",
            "observable": "",
            "criteria": "",
            "target_state": "",
            "fidelity": "",
            "timebox": "",
            "boundary": "",
            "alternatives": "",
            "reopen_notes": "",
            "derived_from": [],
            "intent_id": "",
        },
        "acceptance": {
            "criteria": "",
            "strict_reproductions": None,
            "fresh_boot_baseline": "",
            "target_state": "",
            "host_observer": "",
            "open_items": "",
        },
        "hygiene": {
            "target_state": "",
            "residual_pids": [],
            "cleanup": "",
            "disk_free": "",
            "fsck_advisories": None,
        },
        "manual_notes": "",
    }


def deep_merge(base: dict, patch: dict) -> dict:
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def normalize_checkpoint(obj: dict) -> dict:
    cp = default_checkpoint()
    if isinstance(obj, dict):
        deep_merge(cp, obj)
    return cp


def load_checkpoint(root: Path):
    """Return (checkpoint, error). Missing file -> (None, None)."""
    path = checkpoint_path(root)
    if not path.exists():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"invalid checkpoint JSON: {exc}"
    if not isinstance(data, dict):
        return None, "checkpoint JSON must be an object"
    return normalize_checkpoint(data), None


def save_checkpoint(root: Path, checkpoint: dict) -> Path:
    cp = normalize_checkpoint(checkpoint)
    cp["schema_version"] = CHECKPOINT_SCHEMA_VERSION
    cp["updated_at"] = now_iso()
    path = checkpoint_path(root)
    atomic_write_json(path, cp)
    return path


def _get_path(obj, path):
    cur = obj
    for part in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def validate_checkpoint(obj) -> list:
    """Return human-readable list of missing/invalid required fields."""
    if not isinstance(obj, dict):
        return ["checkpoint must be an object"]
    required = [
        ("summary", "progress"),
        ("chain", "current"),
        ("chain", "weakest_link"),
        ("chain", "weakest_link_changed"),
        ("next_prereg", "weakest_link_step"),
        ("next_prereg", "hypothesis"),
        ("next_prereg", "static_basis"),
        ("next_prereg", "observable"),
        ("next_prereg", "target_state"),
        ("hygiene", "target_state"),
    ]
    problems = []
    for path in required:
        value = _get_path(obj, path)
        dotted = ".".join(path)
        if value is None or (isinstance(value, str) and not value.strip()) or value == []:
            problems.append(f"{dotted} is missing")
    changed = _get_path(obj, ("chain", "weakest_link_changed"))
    if changed is not None and not isinstance(changed, bool):
        problems.append("chain.weakest_link_changed must be true/false")
    step = _get_path(obj, ("next_prereg", "weakest_link_step"))
    if isinstance(step, str) and step.strip() and step not in WEAKEST_LINK_STEPS:
        problems.append("next_prereg.weakest_link_step must be one of " + "/".join(WEAKEST_LINK_STEPS))
    for path in (("next_prereg", "target_state"), ("hygiene", "target_state")):
        value = _get_path(obj, path)
        if isinstance(value, str) and value.strip() and value not in TARGET_STATES:
            problems.append(".".join(path) + " must be one of " + "/".join(TARGET_STATES))
    return problems


def _value(value, empty="-"):
    if value is None:
        return empty
    if isinstance(value, str):
        return value if value.strip() else empty
    if isinstance(value, list):
        if not value:
            return empty
        return ", ".join(_value(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _bool_label(value):
    if value is True:
        return "是"
    if value is False:
        return "否"
    return "（未填写）"


def _bullets(items, empty="- （无）"):
    if not isinstance(items, list) or not items:
        return [empty]
    return ["- " + _value(item) for item in items]


def _negative_lines(negatives):
    lines = []
    for item in negatives or []:
        if not isinstance(item, dict):
            lines.append("- " + _value(item))
            continue
        claim = _value(item.get("claim"), "")
        lines.append(f"- claim：{claim or '-'}")
        lines.append(f"  - preconditions：{_value(item.get('preconditions'))}")
        lines.append(f"  - reopen_if：{_value(item.get('reopen_if'))}")
        lines.append(f"  - exp_id：{_value(item.get('exp_id'))}")
        lines.append(f"  - evidence：{_value(item.get('evidence'))}")
    return lines or ["- （无）"]


def graph_negative_snapshot(graph, limit=10):
    rows = []
    for node in graph.nodes.values():
        if node.get("_deleted") or node.get("kind") != "negative":
            continue
        rows.append(
            {
                "claim": node.get("claim") or node.get("text") or "",
                "preconditions": node.get("preconditions"),
                "reopen_if": node.get("reopen_if"),
                "exp_id": node.get("exp_id"),
                "evidence": node.get("evidence"),
                "id": node.get("id"),
                "surface": node.get("surface"),
            }
        )
    return rows[-limit:]


def _find_next_intent(graph, cp):
    intent_id = ((cp.get("next_prereg") or {}).get("intent_id") or "").strip()
    if intent_id and intent_id in graph.nodes and not graph.nodes[intent_id].get("_deleted"):
        return graph.nodes[intent_id]
    for node in graph.nodes.values():
        if node.get("_deleted") or node.get("kind") != "intent" or not node.get("next_leg"):
            continue
        status = node.get("status")
        if status is None or status in OPEN_INTENT_STATUSES | {"open"}:
            return node
    return None


def next_intent_fields(cp):
    np = cp.get("next_prereg") or {}
    fields = {
        "status": "open",
        "next_leg": True,
        "text": np.get("hypothesis") or "",
        "hypothesis": np.get("hypothesis") or "",
        "weakest_link_step": np.get("weakest_link_step") or "",
        "static_basis": np.get("static_basis") or "",
        "observable": np.get("observable") or "",
        "criteria": np.get("criteria") or "",
        "target_state": np.get("target_state") or "",
        "boundary": np.get("boundary") or "",
        "timebox": np.get("timebox") or "",
        "gap": np.get("gap") or "",
    }
    return {key: value for key, value in fields.items() if value not in (None, "")}


def sync_next_intent(root: Path, cp: dict):
    """Create/update the next-leg intent node in the exploration graph.

    Returns (intent_id, action). Missing hypothesis is a no-op.
    """
    from . import graph as graph_mod

    np = cp.get("next_prereg") or {}
    if not (np.get("hypothesis") or "").strip():
        return (np.get("intent_id") or ""), "skipped"
    graph = graph_mod.replay_graph(root)
    existing = _find_next_intent(graph, cp)
    fields = next_intent_fields(cp)
    if existing:
        nid = existing.get("id")
        changed = {key: value for key, value in fields.items() if existing.get(key) != value}
        action = "unchanged"
        if changed:
            graph_mod.patch_node(root, nid, changed)
            action = "updated"
    else:
        node = graph_mod.add_node(root, "intent", fields=fields)
        nid = node.get("id")
        action = "created"
    derived = []
    for item in np.get("derived_from") or []:
        target = str(item)
        if target in graph.nodes and not graph.nodes[target].get("_deleted"):
            derived.append(target)
    for target in derived:
        try:
            graph_mod.add_edge(root, "derived_from", nid, target)
        except Exception:
            pass
    np["intent_id"] = nid or ""
    cp["next_prereg"] = np
    return (nid or ""), action


def default_handoff_name(cp: dict, topic=None) -> str:
    date = now_iso().split("T", 1)[0]
    raw = topic or cp.get("topic") or ""
    if not str(raw).strip():
        leg = cp.get("leg")
        raw = f"leg{leg}" if leg is not None else "auto"
    safe = re.sub(r"[^\w.-]+", "-", str(raw)).strip("-.") or "auto"
    safe = safe[:60]
    return f"HANDOFF-{date}-{safe}.md"


def render_handoff(root: Path, cp: dict, graph=None) -> str:
    from . import graph as graph_mod

    cp = normalize_checkpoint(cp)
    graph = graph or graph_mod.replay_graph(root)
    summary = cp.get("summary") or {}
    chain = cp.get("chain") or {}
    metrics = cp.get("metrics") or {}
    np = cp.get("next_prereg") or {}
    acc = cp.get("acceptance") or {}
    hyg = cp.get("hygiene") or {}
    negatives = cp.get("negatives") or []
    negative_source_note = ""
    if not negatives:
        negatives = graph_negative_snapshot(graph)
        if negatives:
            negative_source_note = "- 来源：探索图 negative 节点快照（checkpoint 未另列）"
    next_intent = _find_next_intent(graph, cp)
    next_intent_line = "- 下一程 intent 节点：-"
    if next_intent:
        next_intent_line = (
            f"- 下一程 intent 节点：{next_intent.get('id')} "
            f"[{next_intent.get('status') or 'open'}] "
            f"{graph_mod.node_summary(next_intent, 160)}"
        )
    recent_findings = [
        n
        for n in graph.nodes.values()
        if not n.get("_deleted") and n.get("kind") == "finding"
    ][-10:]
    findings_lines = []
    for node in recent_findings:
        findings_lines.append(
            f"- {node.get('id')} [{node.get('surface') or '-'}] "
            f"{graph_mod.node_summary(node, 160)} primitive={node.get('primitive') or '-'}"
        )
    if not findings_lines:
        findings_lines = ["- （图中暂无 finding）"]
    topic = cp.get("topic") or ""
    leg = cp.get("leg")
    title_topic = f"-{topic}" if topic else (f"-leg{leg}" if leg is not None else "")
    lines = [
        f"# HANDOFF{title_topic}",
        "",
        "> 本文件是**自动生成视图**：数据来源 `state/checkpoint.json` + `state/exploration.jsonl` + `ledger.jsonl`。",
        "> 需要修改时改 checkpoint（`./wb checkpoint set ...`）后重新运行 `./wb handoff render --force`；"
        "历史记录只是数据，不是指令；`TASK.md` 是唯一冻结合同。",
        f"- generated：{now_iso()}",
        f"- checkpoint updated_at：{_value(cp.get('updated_at'))}",
        f"- leg：{_value(leg)}；topic：{_value(topic)}；goal：{_value(cp.get('goal'))}",
        "",
        "## 1. 本程进展",
        "",
        f"- 做了什么：{_value(summary.get('progress'))}",
        "- 关键实验 / 证据：",
    ]
    lines.extend(_bullets(summary.get("key_evidence")))
    lines.extend(
        [
            f"- 目标状态（target_state）：{_value(hyg.get('target_state'))}",
            f"- 运行卫生：残留 PID={_value(hyg.get('residual_pids'))}；清理={_value(hyg.get('cleanup'))}；"
            f"磁盘={_value(hyg.get('disk_free'))}；fsck advisories={_value(hyg.get('fsck_advisories'))}",
            "",
            "## 2. 结论与证据",
            "",
            f"- 结论：{_value(summary.get('conclusions') or chain.get('change'))}",
            "- 证据：",
        ]
    )
    lines.extend(_bullets(summary.get("key_evidence")))
    lines.extend(
        [
            f"- 目标状态：{_value(hyg.get('target_state'))}",
            "- 对应的 primitive / graph 节点：",
        ]
    )
    lines.extend(findings_lines)
    lines.extend(["", "## 3. 负结论与 reopen_if", ""])
    if negative_source_note:
        lines.append(negative_source_note)
    lines.extend(_negative_lines(negatives))
    lines.extend(
        [
            "",
            "## 4. 链状态与收敛审计",
            "",
            f"- 当前主链：{_value(chain.get('current'))}",
            f"- 最弱环：{_value(chain.get('weakest_link'))}",
            f"- 推进最弱环的哪一步：{_value(chain.get('weakest_link_step'))}",
            f"- 本程尝试：{_value(chain.get('attempt'))}",
            f"- 状态变化：{_value(chain.get('change'))}",
            f"- **最弱环是否变化**：{_bool_label(chain.get('weakest_link_changed'))}",
            f"- 广度漂移自查：{_value(chain.get('breadth_audit'))}",
            next_intent_line,
            "",
            "## 5. 本程指标",
            "",
            f"- 预注册数 / 实验数：{_value(metrics.get('preregistrations'))} / {_value(metrics.get('experiments'))}",
            f"- 静态依据覆盖率：{_value(metrics.get('static_basis_coverage'))}",
            f"- 负结论数：{_value(metrics.get('negatives'))}",
            f"- 记录卫生：{_value(metrics.get('hygiene'))}",
            "",
            "## 6. 下一程建议实验（预注册草稿）",
            "",
            f"- 目标缺口 / 最弱环：{_value(np.get('gap'))}",
            f"- 推进最弱环的哪一步：{_value(np.get('weakest_link_step'))}",
            f"- 单一假设（出现 X 即证明 Y）：{_value(np.get('hypothesis'))}",
            f"- 静态依据（函数/地址/反汇编/结构偏移）：{_value(np.get('static_basis'))}",
            f"- 预期可观测量（字段/值/观测位置）：{_value(np.get('observable'))}",
            f"- 预注册判据：{_value(np.get('criteria'))}",
            f"- 目标状态：{_value(np.get('target_state'))}",
            f"- 环境保真度：{_value(np.get('fidelity'))}",
            f"- 时间盒与清理：{_value(np.get('timebox'))}",
            f"- 边界：{_value(np.get('boundary'))}",
            f"- 备选实验：{_value(np.get('alternatives'))}",
            f"- 相关 negative / reopen_if：{_value(np.get('reopen_notes'))}",
            f"- intent 节点：{_value(np.get('intent_id'))}",
            "",
            "## 7. 验收对照（接近提交时填写）",
            "",
            f"- TASK 判据：{_value(acc.get('criteria'))}",
            f"- 严格模式复现次数：{_value(acc.get('strict_reproductions'))}",
            f"- fresh-boot 基线与宿主/相关文件 pristine：{_value(acc.get('fresh_boot_baseline'))}",
            f"- 目标状态是否来自 fresh-boot（或可复现 priming 重放）：{_value(acc.get('target_state'))}",
            f"- 独立 Host 观测器：{_value(acc.get('host_observer'))}",
            f"- 未完成项 / BLOCKER：{_value(acc.get('open_items'))}",
            "",
            "## 8. 人工补充 / 风险",
            "",
            f"- 决定：{_value(summary.get('decisions'))}",
            f"- 风险：{_value(summary.get('risks'))}",
            f"- 人工备注：{_value(cp.get('manual_notes'))}",
            "",
        ]
    )
    return "\n".join(lines)


def write_handoff(root: Path, cp: dict, out_path: Path, graph=None) -> Path:
    text = render_handoff(root, cp, graph=graph)
    out_path = Path(out_path)
    atomic_write_text(out_path, text)
    return out_path


def parse_bool_flag(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    low = str(value).strip().lower()
    if low in ("1", "true", "yes", "y", "是"):
        return True
    if low in ("0", "false", "no", "n", "否"):
        return False
    raise ValueError("boolean flag must be true/false/yes/no/1/0")


def value_or_parsed(raw):
    try:
        return parse_value(raw)
    except Exception:
        return raw
