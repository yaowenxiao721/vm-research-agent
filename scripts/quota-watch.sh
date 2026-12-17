#!/usr/bin/env bash
# quota-watch.sh — API 额度看门狗（脱离任何会话独立运行）
# 职责：
#   1) 持续 API 失败（额度耗尽特征，≥8 分钟）→ 优雅停跑 → 等额度重置（默认 03:45，留缓冲）
#      → 小额探测调用确认恢复 → 以【剩余预算】重新拉起长跑（多程接力，状态在外部文件）
#   2) 运行器意外死亡（非 .alldone/.halt/预算耗尽）→ 60s 后按剩余预算直接重启
#   3) 正常终态（.alldone / .halt / 预算窗口过）→ 记录并退出
# 单实例（pidfile）。所有事件追加 runs/quota-watch.log
# 用法: setsid nohup scripts/quota-watch.sh <总预算截止epoch> >/dev/null 2>&1 &
set -uo pipefail
cd "$(dirname "$0")/.."

# 自清洁重入：同 run.sh——剥离宿主嵌套会话变量，防探测/重启的 claude 阻塞在死 socket
if [ "${VMR_CLEAN_ENV:-0}" != "1" ]; then
  exec env -i VMR_CLEAN_ENV=1 \
    HOME="${HOME:-/home/kevin}" USER="${USER:-kevin}" TERM="${TERM:-xterm}" \
    LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    PATH="${HOME:-/home/kevin}/.local/bin:/usr/local/bin:/usr/bin:/bin" \
    bash "$0" "$@"
fi

DEADLINE_EPOCH="${1:?用法: quota-watch.sh <截止epoch>}"
RESET_HM="${RESET_HM:-03:45}"
WATCH_LOG=runs/quota-watch.log
PIDF=runs/.quota-watch.pid
# 只匹配无歧义的 API 失败签名（宽泛词如 balance/quota 会被研究产出文本误触发——2026-12-09 10:51 误杀事故）
ERR_PAT='API Error: Request rejected \(429\)|API Error: 429|\[1308\]|Insufficient [Bb]alance|余额不足|额度已用尽'

CLAUDE_BIN="${CLAUDE_BIN:-$(command -v claude || true)}"
[ -z "$CLAUDE_BIN" ] && CLAUDE_BIN="$HOME/.local/bin/claude"
[ -f lab/api.env ] && source lab/api.env

# 主 key 402/余额不足时自动切换到 ANTHROPIC_AUTH_TOKEN_FALLBACK（写回 api.env + settings.json）
swap_to_fallback(){
  local FB ACTIVE
  [ -f lab/api.env ] || return 1
  FB=$(sed -n 's/^export ANTHROPIC_AUTH_TOKEN_FALLBACK="\(.*\)"/\1/p' lab/api.env | head -1)
  [ -n "$FB" ] || return 1
  ACTIVE=$(sed -n 's/^export ANTHROPIC_AUTH_TOKEN="\(.*\)"/\1/p' lab/api.env | head -1)
  [ "$ACTIVE" = "$FB" ] && return 1
  sed -i "s#^export ANTHROPIC_AUTH_TOKEN=.*#export ANTHROPIC_AUTH_TOKEN=\"$FB\"#" lab/api.env
  if [ -f .claude/settings.json ]; then
    if jq --arg k "$FB" '.env.ANTHROPIC_AUTH_TOKEN=$k' .claude/settings.json > .claude/settings.json.tmp 2>/dev/null; then
      mv .claude/settings.json.tmp .claude/settings.json; chmod 600 .claude/settings.json
    else
      rm -f .claude/settings.json.tmp
    fi
  fi
  export ANTHROPIC_AUTH_TOKEN="$FB"
  wlog "已切换备用 key（尾号 ${FB: -6}）"
  return 0
}

active_key_type(){
  local A P F
  A=$(sed -n 's/^export ANTHROPIC_AUTH_TOKEN="\(.*\)"/\1/p' lab/api.env | head -1)
  P=$(sed -n 's/^export ANTHROPIC_AUTH_TOKEN_PRIMARY="\(.*\)"/\1/p' lab/api.env | head -1)
  F=$(sed -n 's/^export ANTHROPIC_AUTH_TOKEN_FALLBACK="\(.*\)"/\1/p' lab/api.env | head -1)
  if [ -n "$F" ] && [ "$A" = "$F" ]; then echo fallback
  elif [ -n "$P" ] && [ "$A" = "$P" ]; then echo primary
  else echo other; fi
}

primary_key(){ sed -n 's/^export ANTHROPIC_AUTH_TOKEN_PRIMARY="\(.*\)"/\1/p' lab/api.env | head -1; }

# 轻量探测指定 key：HTTP 200 才算可用（不打印 key）
probe_key(){
  PROBE_KEY="$1" timeout 30 python3 - <<'PY' >/dev/null 2>&1
import os,json,urllib.request
key=os.environ.get("PROBE_KEY",""); base=os.environ.get("ANTHROPIC_BASE_URL","").rstrip("/")
if not key or not base: raise SystemExit(1)
body=json.dumps({"model":os.environ.get("ANTHROPIC_MODEL","claude-sonnet-5-5"),"max_tokens":4,"messages":[{"role":"user","content":"hi"}]}).encode()
req=urllib.request.Request(base+"/v1/messages",data=body,headers={"content-type":"application/json","anthropic-version":"2023-06-01","x-api-key":key})
with urllib.request.urlopen(req,timeout=25) as r:
    raise SystemExit(0 if r.status==200 else 1)
PY
}

swap_to_primary(){
  local PK
  PK=$(primary_key); [ -n "$PK" ] || return 1
  sed -i "s#^export ANTHROPIC_AUTH_TOKEN=.*#export ANTHROPIC_AUTH_TOKEN=\"$PK\"#" lab/api.env
  if [ -f .claude/settings.json ]; then
    if jq --arg k "$PK" '.env.ANTHROPIC_AUTH_TOKEN=$k' .claude/settings.json > .claude/settings.json.tmp 2>/dev/null; then
      mv .claude/settings.json.tmp .claude/settings.json; chmod 600 .claude/settings.json
    else
      rm -f .claude/settings.json.tmp
    fi
  fi
  export ANTHROPIC_AUTH_TOKEN="$PK"
  wlog "已切回主 key（尾号 ${PK: -6}）"
  return 0
}

if [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF" 2>/dev/null)" 2>/dev/null; then
  echo "quota-watch 已在运行 (pid $(cat "$PIDF"))" >&2; exit 1
fi
echo $$ > "$PIDF"

wlog(){ echo "[$(date -Is)] $*" >> "$WATCH_LOG"; }
wlog "WATCHDOG 启动 截止=$(date -d "@$DEADLINE_EPOCH" '+%F %T') 重置点=$RESET_HM pid=$$"

runner_pids(){ local p; p=$(cat runs/.runner.pid 2>/dev/null); [ -n "$p" ] && kill -0 "$p" 2>/dev/null && echo "$p"; }
newest_log(){ ls -t runs/runner-*.log 2>/dev/null | head -1; }

# 递归杀进程树（timeout 可能自立进程组，按 PGID 杀会漏，必须走子孙树）
kill_tree(){
  local pid=$1 sig=$2 c
  for c in $(pgrep -P "$pid" 2>/dev/null); do kill_tree "$c" "$sig"; done
  kill -"$sig" "$pid" 2>/dev/null
}

# 只停【本工作区】的进程组。绝不全局 pkill——2026-12-09 15:52 GLM 看门狗用全局 pkill
# 误杀了刚迁移到另一工作区的 DeepSeek 跑（rc=137），此函数即该事故的修复。
stop_run(){
  local pid
  pid=$(cat runs/.runner.pid 2>/dev/null)
  if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then
    pid=$(cat runs/.runner.pgid 2>/dev/null)   # 兜底：组 leader 常等于 runner 外层 PID
  fi
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    wlog "停止本工作区长跑进程树：根 PID $pid（SIGINT → 20s → SIGKILL）"
    kill_tree "$pid" INT; sleep 20; kill_tree "$pid" KILL
  else
    wlog "WARN: 无本工作区运行器身份文件（.runner.pid/.runner.pgid）或进程已不在，未杀任何进程（防跨区误杀）"
  fi
  rm -f .stop
}

relaunch(){
  local remain=$(( DEADLINE_EPOCH - $(date +%s) ))
  if [ "$remain" -le 300 ]; then wlog "剩余预算不足 5min，不再接续"; return 1; fi
  local h; h=$(awk -v s="$remain" 'BEGIN{printf "%.2f", s/3600}')
  rm -f .halt .stop .alldone runs/.runner.pid runs/.runner.pgid
  wlog "接续长跑：剩余 ${h}h（多程接力，从 HANDOFF/GAPS/ledger 恢复）"
  setsid nohup ./run.sh "$h" > "runs/console-resume-$(date +%H%M%S).log" 2>&1 < /dev/null &
}

next_reset_epoch(){
  local t; t=$(date -d "today $RESET_HM" +%s)
  [ "$(date +%s)" -ge "$t" ] && t=$(( t + 86400 ))
  echo "$t"
}

probe_quota(){  # 恢复探测：一次极小调用；rc=0 即恢复（240s 上限，claude 启动+思考有余量）
  local -a MODEL_ARG=()
  [ -n "${ANTHROPIC_MODEL:-}" ] && MODEL_ARG=(--model "$ANTHROPIC_MODEL")
  timeout 240 "$CLAUDE_BIN" -p "reply with: OK" --dangerously-skip-permissions \
    "${MODEL_ARG[@]}" >/dev/null 2>&1
}

fail_streak=0
dead_ticks=0

# 接管外部启动的既有运行器（单工作区约束下唯一的那个；新版 run.sh 会自己写身份文件）
if [ -z "$(runner_pids)" ]; then
  g=$(pgrep -f 'bash \./run\.sh' 2>/dev/null | head -1 || true)
  if [ -n "$g" ]; then
    echo "$g" > runs/.runner.pid
    ps -o pgid= -p "$g" 2>/dev/null | tr -d ' ' > runs/.runner.pgid
    wlog "接管既有运行器 PID $g PGID $(cat runs/.runner.pgid)"
  fi
fi
last_primary_check=0
while :; do
  now=$(date +%s)
  if [ "$now" -ge "$DEADLINE_EPOCH" ]; then wlog "总预算窗口已过，看门狗退出"; break; fi

  if { [ -f .alldone ] || [ -f .halt ]; } && [ -z "$(runner_pids)" ]; then
    wlog "终态=$([ -f .alldone ] && echo .alldone || echo .halt)，长跑收工，看门狗退出"; break
  fi

  # 主 key 优先：当前用备用且主 key 已恢复余额 → 切回主 key 并接续
  if [ "$(active_key_type)" = "fallback" ] && [ $(( now - last_primary_check )) -ge 600 ]; then
    last_primary_check=$now
    PK=$(primary_key)
    if [ -n "$PK" ] && probe_key "$PK"; then
      wlog "主 key 已恢复余额，切回主 key 并接续"
      if swap_to_primary; then stop_run; relaunch; fi
    else
      wlog "主 key 仍不可用，继续使用备用 key"
    fi
  fi

  log=$(newest_log)
  tail_txt=$(tail -c 8192 "$log" 2>/dev/null || true)
  alive=$(runner_pids)

  if [ -n "$alive" ]; then
    dead_ticks=0
    if grep -Eqi "$ERR_PAT" <<<"$tail_txt"; then
      fail_streak=$((fail_streak+1))
    else
      fail_streak=0
    fi
    if [ "$fail_streak" -ge 8 ]; then
      wlog "QUOTA-BREAK：API 失败持续 ${fail_streak} 分钟，判定额度耗尽，停跑等重置"
      stop_run; fail_streak=0
      if grep -Eqi "Insufficient [Bb]alance|HTTP 402|402 Insufficient" <<<"$tail_txt"; then
        if swap_to_fallback; then
          wlog "已切换备用 key，立即接续"
          relaunch || break
        else
        wlog "402 余额不足且无可用备用 key：每 10 分钟探测，直到充值恢复或预算窗口结束（不依赖重置时刻）"
        ok=0
        while [ "$(date +%s)" -lt "$DEADLINE_EPOCH" ]; do
          sleep 600
          if probe_quota; then ok=1; break; fi
          wlog "余额仍未恢复，10 分钟后重试"
        done
        if [ "$ok" = 1 ]; then wlog "余额已恢复"; relaunch || break
        else wlog "预算窗口结束仍未恢复，退出（需充值后用 ./run.sh 新开）"; break; fi
        fi
      else
      # 优先从 429 报错文本解析精确重置时刻（bigmodel 为滚动 5h 窗，报错自带重置时间）
      reset_txt=$(grep -oE "限额将在 [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} 重置" "$log" 2>/dev/null | tail -1 | grep -oE "[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}")
      if [ -n "$reset_txt" ]; then
        rt=$(date -d "$reset_txt" +%s)
        if [ "$(date +%s)" -ge "$rt" ]; then rt=$(( $(date +%s) + 300 )); fi
        wlog "从 429 文本解析重置时刻: $reset_txt（兜底 +5min 缓冲）"
      else
        rt=$(next_reset_epoch)
        wlog "未解析到重置时刻，用固定重置点 $(date -d "@$rt" '+%T')"
      fi
      if [ "$rt" -ge "$DEADLINE_EPOCH" ]; then
        wlog "重置点 $(date -d "@$rt" '+%T') 超出预算窗口，无法接续，退出（人工可用 ./run.sh 新开）"; break
      fi
      wlog "等待重置点 $(date -d "@$rt" '+%F %T') ..."
      while [ "$(date +%s)" -lt "$rt" ]; do sleep 60; done
      ok=0
      for i in $(seq 1 15); do  # 探测最多 ~30 分钟
        if probe_quota; then ok=1; break; fi
        wlog "探测 #$i 未恢复，2 分钟后重试"; sleep 120
      done
      if [ "$ok" = 1 ]; then wlog "探测通过，额度已恢复"; relaunch || break
      else wlog "探测 30 分钟未恢复，退出（人工检查 API 状态）"; break; fi
      fi
    fi
  else
    # 运行器不在：确认非正常终态后重启
    if grep -q "耗尽" <<<"$tail_txt" && grep -q "===" <<<"$tail_txt"; then
      wlog "运行器以预算耗尽正常退出，看门狗退出"; break
    fi
    dead_ticks=$((dead_ticks+1))
    if [ "$dead_ticks" -ge 2 ]; then
      wlog "RUNNER-DIED：运行器意外消失（连续 ${dead_ticks} 次检测），按剩余预算重启"
      relaunch || break
      dead_ticks=0
    fi
  fi
  sleep 60
done
rm -f "$PIDF"
wlog "看门狗退出"
