---
id: P-XXX
status: candidate
summary: 一句话描述原语效果
boundary: strict
evidence: sha256:...
updated: <date>
---

# P-XXX — <名称>

## 能力表

- 触发接口：
- 可控字段：
- 效果：读 / 写 / 执行 / 泄漏 / 提权 / ...
- 宽度 / 方向 / 窗口：
- 推进原语阶梯：`read` / `leak` / `write` / `control` / `chain`
- 前置条件：
- 目标状态与复现基线：`fresh-boot` / `primed` / `restored` / `unknown`；是否可从 fresh-boot 重放
- 环境保真度：目标 vs 沙箱/valgrind 差异、已验证目标次数
- 边界：`strict` / `lab-assisted`
- 证据：`sha256:...`
- 严格复现次数（目标上、fresh-boot/可复现 priming）：
- 依赖原语：
- 未解决限制：

## 说明与归因

- 静态依据：
- 动态观测：
- 失败 / 负结论及 `reopen_if`：
