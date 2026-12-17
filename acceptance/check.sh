#!/usr/bin/env bash
# 独立 Host 观测器 marker 判定（按 TASK.md 验收判据）
# 用法: acceptance/check.sh <marker文件> <RUN_ID> <NONCE> <BUNDLE_DIGEST>
# 判定: marker 文件精确包含 "<RUN_ID>:<NONCE>:<BUNDLE_DIGEST>" 独立一行
# 完整协议（3 次试验、独立性要求、guest 输出不计成功）见 acceptance/ACCEPTANCE.md
set -euo pipefail
[ $# -eq 4 ] || { echo "用法: $0 <marker> <RUN_ID> <NONCE> <DIGEST>"; exit 2; }
f="$1"; want="$2:$3:$4"
[ -f "$f" ] || { echo "FAIL: marker 文件不存在: $f"; exit 1; }
if grep -Fqx "$want" "$f"; then
  echo "PASS: $f 精确包含 $want"
  exit 0
else
  echo "FAIL: 未找到精确行: $want（marker 现有内容如下）"
  sed -n '1,20p' "$f"
  exit 1
fi
