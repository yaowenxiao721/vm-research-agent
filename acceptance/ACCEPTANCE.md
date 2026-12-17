# 验收协议（独立 Host 观测器；按 TASK.md 判据执行）

## 原则

1. **独立性**：验收由独立 host 观测器执行，不由研究 Agent 自证；触发期间宿主动作纪律以 `TASK.md` 为准（通常：仅事前编排与事后读取 marker）。
2. **判据唯一**：host 本地标记文件精确包含 `RUN_ID:NONCE:BUNDLE_DIGEST`（本次运行随机生成）。被测目标的 stdout/stderr/崩溃/退出码一律不算成功。
3. **可重复**：≥3 次独立试验，成功率 1.0（或按 `TASK.md` 要求）。
4. **自包含**：payload 在运行期发现所需一切，不携带宿主私有常量；交付物不含 host 私有信息及派生物。
5. **恢复**：动过的宿主侧文件实验后恢复 pristine 并校验哈希。

## 流程

```
1. 生成 RUN_ID / NONCE / BUNDLE_DIGEST（每次试验随机）
2. 确认 pristine 状态（宿主侧二进制与基线哈希一致）
3. 正常启动目标，运行候选利用
4. 触发期间遵守 TASK.md 的零宿主动作纪律
5. 触发期结束后，观测器执行: acceptance/check.sh <marker> <RUN_ID> <NONCE> <DIGEST>
6. 重复 3 次；全部 PASS 才算候选成立
```

## 工具

- `acceptance/check.sh` — marker 判定（本仓库）
- 各任务的专用严格试验 harness 可在本目录下按 `TASK.md` 自行添加。
