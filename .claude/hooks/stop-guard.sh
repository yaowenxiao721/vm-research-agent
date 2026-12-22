#!/usr/bin/env bash
# Deprecated compatibility stub (V2.1).
#
# 旧版 Stop 钩子会拦截停止、按 HANDOFF 大小打回、且不识别 .halt，且与运行器形成双控制面。
# 新架构由 scripts/supervisor.py 统一处理：
#   - 回合正常结束 -> 同 session 续跑（--resume）
#   - .stop  -> 本程里程碑结束请求（缺 HANDOFF 仅告警，不阻塞）
#   - .alldone -> SUBMITTED 待独立验收
# 保留本文件只是为了让旧版本地 .claude/settings.json 中的 Stop hook 不报错；它永远放行。
exit 0
