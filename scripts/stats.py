#!/usr/bin/env python3
"""stats.py — 研究质量指标快照（巡检用，无 jq 依赖）。"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path


def iso_to_ts(raw):
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def record_text(rec, keys):
    parts = []
    for key in keys:
        if key in rec and rec[key] is not None:
            parts.append(str(rec[key]))
    return " ".join(parts)


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    ledger = root / "ledger.jsonl"
    if not ledger.exists():
        print("no ledger")
        return 0

    entries = []
    with open(ledger, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except Exception:
                obj = {"raw": line.strip()}
            if isinstance(obj, dict):
                entries.append(obj)

    handoffs = sorted(
        root.glob("HANDOFF-*.md"),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    latest = handoffs[0] if handoffs else None
    since_ts = latest.stat().st_mtime if latest else None

    seg = []
    for rec in entries:
        if since_ts is None:
            seg.append(rec)
            continue
        ts = iso_to_ts(rec.get("ts"))
        if ts is not None and ts >= since_ts:
            seg.append(rec)

    def event_name(rec):
        return str(rec.get("ev") or rec.get("kind") or rec.get("event") or "?")

    prereg = sum(1 for r in seg if re.search(r"prereg|pre_registered", event_name(r), re.I))
    results = sum(1 for r in seg if re.search(r"result|verdict", event_name(r), re.I))

    neg_pat = re.compile(r"negative|负|关闭|驳回|作废|confound", re.I)
    static_pat = re.compile(r"0x[0-9a-f]{5,}|静态|static|反汇编", re.I)
    neg = 0
    static = 0
    for rec in seg:
        text = record_text(rec, ("verdict", "summary", "conclusion", "note"))
        if neg_pat.search(text):
            neg += 1
        static_text = text + " " + record_text(rec, ("purpose",))
        if static_pat.search(static_text):
            static += 1

    print(
        f"ledger 总行: {len(entries)}  | 本程（自 {latest.name if latest else 'none'}）: "
        f"条目 {len(seg)} 预注册 {prereg} 结果 {results} 负结论 {neg} 静态引用 {static}"
    )

    if latest:
        print(f"最新 HANDOFF: {latest.name}")
        try:
            htext = latest.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            htext = []
        chain_lines = [x for x in htext if re.search(r"链状态|最弱环", x)]
        metric_lines = [x for x in htext if re.search(r"预注册|静态依据|指标", x)]
        print(chain_lines[0][:160] if chain_lines else "  ⚠ 缺链状态")
        print(metric_lines[0][:160] if metric_lines else "  ⚠ 缺指标/预注册依据")

    chain_md = root / "CHAIN.md"
    print("CHAIN 主链:")
    if chain_md.exists():
        shown = 0
        for line in chain_md.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.match(r"^### C[0-9]", line):
                print(line)
                shown += 1
                if shown >= 6:
                    break
    return 0


if __name__ == "__main__":
    sys.exit(main())
