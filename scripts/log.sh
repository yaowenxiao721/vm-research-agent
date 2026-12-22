#!/usr/bin/env bash
# log.sh — ledger 追加器兼容入口；实际实现见 scripts/log.py
# 用法:
#   scripts/log.sh '{"kind":"result","note":"..."}'
#   scripts/log.sh kind=result note="S78 identity solved"
set -euo pipefail
cd "$(dirname "$0")/.."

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
exec "$PY" scripts/log.py "$@"
