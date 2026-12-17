#!/usr/bin/env bash
# Stop 钩子（第二层防线）：阶段未完成则打回同一回合继续。
# 放行条件：.stop 里程碑存在（且最新 HANDOFF 合格）/ .alldone（最终 HANDOFF 存在）/
# VMR_ALLOW_STOP=1 / 连续打回超过 CAP（防死循环，放行并重置）。
set -u
cd "${CLAUDE_PROJECT_DIR:-.}" 2>/dev/null || exit 0

input=$(cat)
sid=$(jq -r '.session_id // "nosession"' <<<"$input" 2>/dev/null || echo nosession)
active=$(jq -r '.stop_hook_active // false' <<<"$input" 2>/dev/null || echo false)

state_dir=.claude/state
mkdir -p "$state_dir"
counter="$state_dir/stop-${sid}.count"
CAP=6

# 里程碑：.stop 存在时，最新 HANDOFF 必须含"链状态"与"本程指标/预注册依据"
if [ -f .stop ] && [ ! -f .alldone ]; then
  latest=$(ls -t HANDOFF-*.md 2>/dev/null | head -1)
  if [ -z "$latest" ] || ! grep -qE "链状态|最弱环|Q1" "$latest"; then
    rm -f "$counter"
    reason=".stop 存在但最新 HANDOFF 缺少“链状态”一节。补齐后再结束：Q1 当前主链（CHAIN.md 的 C<n>）与最弱环；Q2 本程每个实验补了哪一环（实验 ID + 预注册判据）；Q3 若未推进链，链状态如何变化、下一程打哪条。中间产物（原语/负结论/泄漏）不等于目标达成，必须回答它在推进哪条链。"
    jq -n --arg r "$reason" '{decision:"block", reason:$r}'
    exit 0
  fi
  if ! grep -qE "预注册|静态依据|指标" "$latest"; then
    rm -f "$counter"
    reason=".stop 存在但最新 HANDOFF 缺少“本程指标/预注册依据”。补上后再结束：预注册数/实验数、静态依据覆盖率、负结论数、链状态变化。预注册必须带静态依据（函数/地址/反汇编片段）与预期可观测量。"
    jq -n --arg r "$reason" '{decision:"block", reason:$r}'
    exit 0
  fi
  rm -f "$counter"
  exit 0
fi

# 全部完成：要求存在最终 HANDOFF（合同验收由人工/独立观测器确认）
if [ -f .alldone ]; then
  latest=$(ls -t HANDOFF-*.md 2>/dev/null | head -1)
  if [ -z "$latest" ]; then
    rm -f "$counter"
    reason=".alldone 被拒绝：没有最终 HANDOFF-*.md。按 TASK.md 完成目标并写好最终 HANDOFF/验收证据后再 touch .alldone。"
    jq -n --arg r "$reason" '{decision:"block", reason:$r}'
    exit 0
  fi
  rm -f "$counter"
  exit 0
fi

# 显式放行
if [ "${VMR_ALLOW_STOP:-0}" = "1" ]; then
  rm -f "$counter"
  exit 0
fi

# 计数：fresh stop 重置预算，连续打回递增
if [ "$active" = "false" ]; then n=0; else n=$(cat "$counter" 2>/dev/null || echo 0); fi
n=$((n+1))
echo "$n" > "$counter"
echo "$(date -Is) BLOCK#$n sid=$sid" >> "$state_dir/stop-guard.log"

if [ "$n" -ge "$CAP" ]; then
  printf '{"systemMessage":"stop-guard: 已连续打回 %s 次，放行本次停止（防死循环），计数器已重置。请人工检查是否空转。"}\n' "$CAP"
  rm -f "$counter"
  exit 0
fi

reason="阶段尚未完成：.stop 里程碑文件不存在。按 CLAUDE.md 继续：(1) 检查 GAPS.md / CHAIN.md 当前缺口与最弱环，继续当前线或切换下一条并更新它们；(2) 新发现先落盘（primitives/、ledger.jsonl、evidence/）再继续；(3) 卡住走脱困阶梯，不降低标准、不空转；(4) 只有真正完成阶段性目标并写好 HANDOFF-*.md 后才允许 touch .stop。"
jq -n --arg r "$reason" '{decision:"block", reason:$r}'
exit 0
