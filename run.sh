#!/usr/bin/env bash
# research-agent 长跑运行器 — 三层防线 + 多程接力
#   ① 问不出：bypassPermissions + --permission-prompts none（AskUserQuestion 被移除）
#   ② 停不掉：Stop 钩子（.claude/hooks/stop-guard.sh）打回未完成的收工
#   ③ 死了续：进程退出/崩溃/单回合超时 → --resume 同一会话 + 反放弃续跑提示
#   ④ 程间接力：单对话【无时间预算】，写 HANDOFF 后 touch .stop = 本程完成
#                → 运行器立即开下一程【新会话】（干净上下文读外部状态满血复活）
#
# 总退出条件（只有这四个）：
#   - 总时间预算耗尽（参数，默认 12h；这是所有程加起来的墙钟总量）
#   - .alldone 出现（Agent：TASK.md 目标全部达成并通过验收，写最终 HANDOFF 后 touch）
#   - .halt 出现（人工急停）或磁盘水位 <10G
#   - 连续 3 个空转程（程内 ledger/GAPS 零变化，防死循环烧 token）
#
# 用法: ./run.sh [总预算小时数，默认 12] [额外传给 claude 的参数...]
set -uo pipefail
cd "$(dirname "$0")"

# 自清洁重入：剥离宿主会话注入的 CLAUDE_*/socket 环境变量。
# 嵌套启动（从另一个 Claude 会话的 shell 里跑本脚本）时，子 claude 会尝试连宿主
# messaging socket；宿主 socket 死亡后子 claude 永久阻塞（2026-12-09 凌晨事故根因）。
if [ "${VMR_CLEAN_ENV:-0}" != "1" ]; then
  exec env -i VMR_CLEAN_ENV=1 \
    HOME="${HOME:-/home/kevin}" USER="${USER:-kevin}" TERM="${TERM:-xterm}" \
    LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    PATH="${HOME:-/home/kevin}/.local/bin:/usr/local/bin:/usr/bin:/bin" \
    bash "$0" "$@"
fi

CLAUDE_BIN="${CLAUDE_BIN:-$(command -v claude || true)}"
[ -z "$CLAUDE_BIN" ] && CLAUDE_BIN="$HOME/.local/bin/claude"
[ -x "$CLAUDE_BIN" ] || { echo "FATAL: claude CLI 不存在（试过 PATH 和 ~/.local/bin）"; exit 1; }

# 凭据与 API 配置（gitignored，子进程全部继承）
[ -f lab/api.env ]     && source lab/api.env
[ -f lab/secrets.env ] && source lab/secrets.env
export ANTHROPIC_BASE_URL="${ANTHROPIC_BASE_URL:-}" ANTHROPIC_AUTH_TOKEN="${ANTHROPIC_AUTH_TOKEN:-}"

BUDGET_HOURS="${1:-12}"
[ $# -gt 0 ] && shift
EXTRA=("$@")

DEADLINE=$(( $(date +%s) + $(awk -v h="$BUDGET_HOURS" 'BEGIN{printf "%d", h*3600}') ))
STOP=.stop; ALLDONE=.alldone; HALT=.halt
rm -f "$STOP" "$ALLDONE"
STAMP=$(date +%Y%m%d-%H%M%S)
LOG="runs/runner-$STAMP.log"
PROMPTS="${PROMPT_DIR:-prompts}"
mkdir -p runs .claude/state
# 本工作区进程身份（看门狗精确停止用；多工作区并存时防跨区误杀）
echo $$ > runs/.runner.pid
ps -o pgid= -p $$ 2>/dev/null | tr -d ' ' > runs/.runner.pgid

# 单回合 API 调用硬上限（秒）：防挂死，不是会话预算；SIGINT 优雅截断后同会话续跑
TURN_TIMEOUT="${TURN_TIMEOUT:-5400}"
turn_cap(){ timeout -k 60 -s INT "$TURN_TIMEOUT" "$@"; }

# --permission-prompts none 需要 v2.1.259+
VER=$("$CLAUDE_BIN" --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)
MIN="2.1.259"
PPN=()
if [ -n "$VER" ] && [ "$(printf '%s\n' "$MIN" "$VER" | sort -V | head -1)" = "$MIN" ]; then
  PPN=(--permission-prompts none)
fi

MODEL_ARGS=()
[ -n "${ANTHROPIC_MODEL:-}" ] && MODEL_ARGS=(--model "$ANTHROPIC_MODEL")
COMMON=(--dangerously-skip-permissions "${PPN[@]}" "${MODEL_ARGS[@]}" --output-format json "${EXTRA[@]}")

log(){ echo "[$(date -Is)] $*" | tee -a "$LOG"; }

disk_guard(){
  local avail; avail=$(df --output=avail -k . | tail -1)
  if [ "${avail:-999999999}" -lt 10000000 ]; then  # <10G
    : > "$HALT"
    log "DISK GUARD 触发（剩余 ${avail}KB），halt"
  fi
}

left_min(){ echo $(( (DEADLINE - $(date +%s)) / 60 )); }

log "=== research-agent 长跑启动 总预算=${BUDGET_HOURS}h model=${ANTHROPIC_MODEL:-unset} claude=v${VER:-?} ==="

leg=0
empty_legs=0
while [ ! -f "$ALLDONE" ] && [ ! -f "$HALT" ] && [ "$(date +%s)" -lt "$DEADLINE" ]; do
  leg=$((leg+1))
  leg_start=$(date +%s)
  ledger_before=$(wc -l < ledger.jsonl 2>/dev/null || echo 0)
  gaps_before=$(stat -c %Y GAPS.md 2>/dev/null || echo 0)

  # ---- 本程：新会话（首发或上一程里程碑后新开） ----
  log "--- LEG $leg 开始（新会话）剩余 $(left_min)min ---"
  rm -f "$STOP"
  sid=""
  out=$(turn_cap "$CLAUDE_BIN" -p "$(cat "$PROMPTS/boot.md")" "${COMMON[@]}" 2>>"$LOG") || log "LEG $leg 首发退出码非零（继续）"
  sid=$(jq -r '.session_id // empty' <<<"$out" 2>/dev/null)
  log "LEG $leg 首发完成 session=${sid:-?}"
  jq -r '.result // "(no result)"' <<<"$out" 2>/dev/null | tail -c 1500 >> "$LOG"; echo >> "$LOG"

  # ---- 本程内：同会话续跑，直到 .stop（里程碑）或总预算/halt ----
  iter=0
  while [ ! -f "$STOP" ] && [ ! -f "$ALLDONE" ] && [ ! -f "$HALT" ] && [ "$(date +%s)" -lt "$DEADLINE" ]; do
    disk_guard
    [ -f "$HALT" ] && break
    iter=$((iter+1))
    if [ -n "$sid" ]; then
      out=$(turn_cap "$CLAUDE_BIN" -p "$(cat "$PROMPTS/continue.md")" "${COMMON[@]}" --resume "$sid" 2>>"$LOG")
    else
      out=$(turn_cap "$CLAUDE_BIN" -p "$(cat "$PROMPTS/boot.md")" "${COMMON[@]}" 2>>"$LOG")
    fi
    rc=$?
    newsid=$(jq -r '.session_id // empty' <<<"$out" 2>/dev/null)
    [ -n "$newsid" ] && sid="$newsid"
    log "LEG $leg 续跑 #$iter rc=$rc 剩余 $(left_min)min"
    jq -r '.result // "(no result)"' <<<"$out" 2>/dev/null | tail -c 1500 >> "$LOG"; echo >> "$LOG"
    if [ $rc -ne 0 ]; then
      backoff=$(( iter * 15 )); [ $backoff -gt 120 ] && backoff=120
      log "非零退出，退避 ${backoff}s"
      sleep "$backoff"
    fi
  done

  # ---- 本程收尾：判定里程碑/耗尽，空转保护 ----
  leg_min=$(( ($(date +%s) - leg_start) / 60 ))
  if [ -f "$STOP" ] || [ -f "$ALLDONE" ]; then
    log "--- LEG $leg 里程碑达成（用时 ${leg_min}min，HANDOFF 已写）---"
  else
    log "--- LEG $leg 因总预算/halt 结束（用时 ${leg_min}min）---"
  fi
  ledger_after=$(wc -l < ledger.jsonl 2>/dev/null || echo 0)
  gaps_after=$(stat -c %Y GAPS.md 2>/dev/null || echo 0)
  if [ "$ledger_after" = "$ledger_before" ] && [ "$gaps_after" = "$gaps_before" ] && [ "$leg_min" -lt 5 ]; then
    empty_legs=$((empty_legs+1))
    log "警告：空转程 $empty_legs/3（ledger/GAPS 无变化且 <5min）"
    [ "$empty_legs" -ge 3 ] && { log "连续 3 个空转程，halt（防死循环烧 token）"; : > "$HALT"; }
  else
    empty_legs=0
  fi
done

if [ -f "$ALLDONE" ]; then
  log "=== 研究目标全部完成（.alldone）。查最终 HANDOFF 与 acceptance ==="
elif [ -f "$HALT" ]; then
  log "=== 人工/保护性停止（.halt）==="
else
  log "=== 总预算 ${BUDGET_HOURS}h 耗尽，共 $leg 程。重跑 ./run.sh 继续（状态全在外部文件）==="
fi
