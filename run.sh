#!/usr/bin/env bash
# research-agent V2 长跑入口 — 只有一个控制面：scripts/supervisor.py
#
# 用法: ./run.sh [总预算小时数，默认 12] [额外传给 claude 的参数...]
#
# 生命周期（暂停/恢复/停止/提交/延长预算/查看状态）：
#   scripts/ctl.sh status | pause | resume | stop | submit | extend <hours>
#
# 设计说明：
#   - 不再有 quota-watch / extend-watch / stop-guard 这类并行写状态的后台脚本。
#   - supervisor 负责：持久状态机、会话交接、API 失败等待、deadline、磁盘保护、
#     空转保护、子进程组管理、崩溃恢复与受保护文件完整性校验。
#   - 子进程环境在 supervisor 内部清洗（剥离嵌套 CLAUDE_* 变量；不注入 lab/secrets.env）。
set -euo pipefail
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

PY="$(pick_python)" || { echo "FATAL: 需要 Python 3.8+（可设置 PYTHON_BIN）" >&2; exit 1; }
exec "$PY" scripts/supervisor.py run "$@"
