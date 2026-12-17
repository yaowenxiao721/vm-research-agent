#!/usr/bin/env bash
# log.sh — ledger 追加器：用【系统真实时钟】打 ts，模型只提供内容。
# 用法:
#   scripts/log.sh '{"kind":"result","note":"..."}'          # JSON 主体（不要带 ts，会被真实时间覆盖）
#   scripts/log.sh kind=result note="S78 identity solved"     # 等价键值形式
# 为什么存在：模型没有时钟，手写 ts 是估算——长会话漂移可达数小时
# （2026-12-09 出现 14:55 条目时真实时间 12:05）。ts 必须来自本脚本。
set -euo pipefail
cd "$(dirname "$0")/.."

if [ $# -eq 1 ]; then
  payload=$1
else
  payload=$'{'
  first=1
  for kv in "$@"; do
    k=${kv%%=*}; v=${kv#*=}
    [ $first = 1 ] || payload+=,
    payload+=$(printf '%s:%s' "$(jq -Rn --arg k "$k" '$k')" "$(jq -Rn --arg v "$v" '$v')")
    first=0
  done
  payload+=$'}'
fi

jq -c --arg ts "$(date -Is)" '.ts = $ts' <<<"$payload" >> ledger.jsonl
tail -1 ledger.jsonl >&2
