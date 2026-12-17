#!/usr/bin/env bash
# extend-watch.sh — 预算延长接力器
# 不改动正在运行的 runner：等它自然结束（或意外死亡）后，按 .deadline 的剩余时间
# 启动新一程（新会话，从外部状态恢复），并同步替换看门狗。
# 单实例，日志 runs/extend-watch.log
set -uo pipefail
cd "$(dirname "$0")/.."
LOG=runs/extend-watch.log
PIDF=runs/.extend-watch.pid
DL_FILE=.deadline

log(){ echo "[$(date -Is)] $*" >> "$LOG"; }

if [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF" 2>/dev/null)" 2>/dev/null; then
  echo "extend-watch 已在运行 (pid $(cat "$PIDF"))" >&2; exit 1
fi
echo $$ > "$PIDF"
log "接力器启动 pid=$$ 目标截止=$(date -d "@$(cat "$DL_FILE")" '+%F %T')"

runner_alive(){ pgrep -f 'bash \./run\.sh' >/dev/null 2>&1; }
# 本工作区的孤儿 agent（runner 死了但 claude 还活着）：此时不能起新 runner，否则两个 agent 抢同一实验台
agents_alive(){
  local p
  for p in $(pgrep -f 'permission-prompts none' 2>/dev/null); do
    [ "$(readlink "/proc/$p/cwd" 2>/dev/null)" = "$PWD" ] && return 0
  done
  return 1
}

while :; do
  if [ -f .alldone ] || [ -f .halt ]; then log "终态标志出现，退出"; break; fi
  if ! runner_alive; then
    sleep 60
    runner_alive && continue
    if agents_alive; then
      log "runner 已退出但本工作区仍有孤儿 agent，等待其自然结束（不重复启动）"
      continue
    fi
    [ -f .alldone ] || [ -f .halt ] && { log "终态标志出现，退出"; break; }
    DL=$(cat "$DL_FILE" 2>/dev/null || echo 0)
    REM=$(( DL - $(date +%s) ))
    if [ "$REM" -le 300 ]; then log "剩余预算 ${REM}s 不足，退出"; break; fi
    H=$(awk -v s="$REM" 'BEGIN{printf "%.2f", s/3600}')
    # 替换旧看门狗（只杀 quota-watch 脚本本身）
    if [ -f runs/.quota-watch.pid ]; then
      OP=$(cat runs/.quota-watch.pid 2>/dev/null || true)
      if [ -n "$OP" ] && tr '\0' ' ' < "/proc/$OP/cmdline" 2>/dev/null | grep -q "quota-watch.sh"; then
        kill "$OP" 2>/dev/null; log "已停止旧看门狗 pid=$OP"
      fi
    fi
    rm -f .stop
    log "启动新一程: 剩余 ${H}h（截止 $(date -d "@$DL" '+%F %T')）"
    setsid nohup ./run.sh "$H" > "runs/console-ext-$(date +%H%M%S).log" 2>&1 < /dev/null &
    sleep 2
    setsid nohup bash scripts/quota-watch.sh "$DL" >/dev/null 2>&1 < /dev/null &
    log "新 runner 与看门狗已启动"
    break
  fi
  sleep 60
done
rm -f "$PIDF"
log "接力器退出"
