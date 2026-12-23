[supervisor 收尾阶段] 总预算即将耗尽，这是本程的 settlement 回合。

不要再启动新的长实验、不要开始新的攻击线或大范围探测。请按顺序：
1. 把已经得到但尚未落盘的发现、负结论、原语状态写进 `GAPS.md` / `CHAIN.md` / `primitives/` / `scripts/log.sh`；必要时用 `./wb record` 把关键结论和证据 sha 写进探索图（负结论保留 `preconditions` 与 `reopen_if`）；写回带 `surface`、`symbol/interface`、`static_refs`、`exp_id`、`boundary`、`evidence`（格式见 `templates/WRITEBACK-TEMPLATE.md`）；
2. 检查本程打开的缺口和链状态，写清下一步候选；可用 `./wb surface stats` / `./wb graph query --open` 复核覆盖；
3. 按 `templates/HANDOFF-TEMPLATE.md` 写 `HANDOFF-<日期>-<主题>.md`，包含进展 / 结论 / 负结论与 `reopen_if` / 链状态 / 本程指标 / **下一程预注册草稿**；如接近提交，附验收对照（TASK 判据、严格复现、宿主 pristine、独立 Host 观测器）；
4. 正常结束本回合，由 supervisor 记录并停止。

不要伪造完成，不要降低武器化标准；未完成的实验如实写进 HANDOFF。
