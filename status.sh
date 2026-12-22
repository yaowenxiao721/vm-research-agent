#!/usr/bin/env bash
# status.sh — 一屏看进度
# 用法: ./status.sh          单次快照
#       watch -c ./status.sh 持续监视（每 2s）
set -uo pipefail
cd "$(dirname "$0")"

pick_python() {
  if [ -n "${PYTHON_BIN:-}" ] && "$PYTHON_BIN" -c 'import sys' >/dev/null 2>&1; then
    printf '%s\n' "$PYTHON_BIN"
    return 0
  fi
  local p
  for p in python3 python; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
      printf '%s\n' "$p"
      return 0
    fi
  done
  return 1
}
PY="$(pick_python)" || { echo "需要 Python 3.8+" >&2; exit 1; }

line(){ printf '\n\033[1;36m== %s ==\033[0m\n' "$1"; }

line "Supervisor 状态"
"$PY" scripts/supervisor.py ctl status || echo "（尚未初始化）"

line "V3 workbench 状态（可选工作台）"
"$PY" tools/wb.py status 2>/dev/null || echo "（wb 尚未初始化或未创建状态）"

line "最近运行日志"
log=$(ls -t runs/runner-*.log 2>/dev/null | head -1)
if [ -n "$log" ]; then
  echo "当前日志: $log"
  tail -n 8 "$log"
else
  echo "（尚无运行日志）"
fi

line "里程碑（HANDOFF，新→旧）"
ls -t HANDOFF-*.md 2>/dev/null | head -3 | while read -r f; do echo "--- $f"; head -5 "$f" | tail -4; done

line "账本最近 6 条"
"$PY" - <<'PY' 2>/dev/null || echo "（空）"
import json
from pathlib import Path
p = Path("ledger.jsonl")
if p.exists():
    lines = [x for x in p.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()][-6:]
    for line in lines:
        try:
            o = json.loads(line)
            note = o.get("note") or o.get("conclusion") or o.get("summary") or ""
            print(f"{o.get('ts','?')} [{o.get('kind') or o.get('event') or '?'}] {str(note)[:100]}")
        except Exception:
            print(line[:120])
PY

line "缺口图主线"
grep -E "^### G[0-9]+|^## BLOCKER" GAPS.md 2>/dev/null || echo "（无）"

line "原语库"
n=$(grep -c "^| \[" primitives/INDEX.md 2>/dev/null || echo 0)
echo "共 ${n} 条；最近更新："
ls -t primitives/*.md 2>/dev/null | head -3 | sed 's/^/  /'

line "磁盘"
df -h . | tail -1
du -sh runs evidence 2>/dev/null
