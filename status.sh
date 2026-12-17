#!/usr/bin/env bash
# status.sh — 一屏看进度
# 用法: ./status.sh          单次快照
#       watch -c ./status.sh 持续监视（每 2s）
set -uo pipefail
cd "$(dirname "$0")"

line(){ printf '\n\033[1;36m== %s ==\033[0m\n' "$1"; }

line "运行器"
if pgrep -af "bash \./run\.sh" | grep -v grep | head -3; then
  log=$(ls -t runs/runner-*.log 2>/dev/null | head -1)
  [ -n "$log" ] && echo "当前日志: $log" && grep -E '启动|续跑|里程碑|耗尽|GUARD' "$log" | tail -5
else
  echo "（未在运行）最近一次：$(ls -t runs/runner-*.log 2>/dev/null | head -1)"
fi

line "里程碑（HANDOFF，新→旧）"
ls -t HANDOFF-*.md 2>/dev/null | head -3 | while read -r f; do echo "--- $f"; head -5 "$f" | tail -4; done || echo "（尚无）"

line "账本最近 6 条"
[ -s ledger.jsonl ] && tail -6 ledger.jsonl | jq -r '"\(.ts // "?") [\(.kind // .event // "?")] \((.note // .conclusion // .summary // "") | .[0:100])"' 2>/dev/null || echo "（空）"

line "缺口图主线"
grep -E "^### G[0-9]+|^## BLOCKER" GAPS.md 2>/dev/null || echo "（无）"

line "原语库"
n=$(grep -c "^| \[" primitives/INDEX.md 2>/dev/null || echo 0)
echo "共 ${n} 条；最近更新："
ls -t primitives/*.md 2>/dev/null | head -3 | sed 's/^/  /'

line "Stop 钩子打回（今日）"
today=$(date +%Y-%m-%d)
c=$(grep -c "$today.*BLOCK" .claude/state/stop-guard.log 2>/dev/null || echo 0)
echo "今日被打回继续工作 ${c} 次"

line "磁盘"
df -h . | tail -1
du -sh runs evidence 2>/dev/null
