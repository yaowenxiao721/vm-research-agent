#!/usr/bin/env bash
# stats.sh — 研究质量指标快照（巡检用）
# 用法: scripts/stats.sh
set -uo pipefail
cd "$(dirname "$0")/.."
L=ledger.jsonl
[ -f "$L" ] || { echo "no ledger"; exit 0; }

total=$(wc -l < "$L")
latest_h=$(ls -t HANDOFF-*.md 2>/dev/null | head -1)
if [ -n "$latest_h" ]; then
  since=$(stat -c %y "$latest_h" | cut -d. -f1 | sed 's/ /T/')
  seg=$(jq -r --arg t "$since" 'select(.ts >= $t) | (.ev // .kind // "?")' "$L" 2>/dev/null)
else
  seg=$(jq -r '(.ev // .kind // "?")' "$L" 2>/dev/null)
fi
prereg=$(grep -ciE "prereg|pre_registered" <<<"$seg" || true)
results=$(grep -ciE "result|verdict" <<<"$seg" || true)
neg=$(jq -r --arg t "${since:-1970-01-01T00:00:00}" 'select(.ts >= $t) | ((.verdict // .summary // .conclusion // .note // "")|tostring)' "$L" 2>/dev/null | grep -ciE "negative|NEGATIVE|负|关闭|驳回|作废|confound" || true)
static=$(jq -r --arg t "${since:-1970-01-01T00:00:00}" 'select(.ts >= $t) | ((.verdict // .summary // .conclusion // .note // .purpose // "")|tostring)' "$L" 2>/dev/null | grep -cE "0x[0-9a-f]{5,}|静态|static|反汇编" || true)
echo "ledger 总行: $total  | 本程（自 $(basename "${latest_h:-none}")）: 条目 $(( $(wc -l <<<"$seg") )) 预注册 $prereg 结果 $results 负结论 $neg 静态引用 $static"
if [ -n "$latest_h" ]; then
  echo "最新 HANDOFF: $latest_h"
  grep -m1 -E "链状态|最弱环" "$latest_h" | cut -c1-160 || echo "  ⚠ 缺链状态"
  grep -m1 -E "预注册|静态依据|指标" "$latest_h" | cut -c1-160 || echo "  ⚠ 缺指标/预注册依据"
fi
echo "CHAIN 主链:"; grep -E "^### C[0-9]" CHAIN.md 2>/dev/null | head -6
