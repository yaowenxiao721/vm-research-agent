# 实验预注册 EXP-<编号>

> 每个实验只验证一个假设；先写预注册，再跑实验。缺失静态依据或预期可观测量的预注册不合格。

- 关联 intent / 缺口 / 最弱环：
- 单一假设（出现 X 即证明 Y）：
- 静态依据：
  - 函数 / 地址 / 反汇编片段：
  - 数据结构偏移 / 字段：
- 预期可观测量：
  - 观测字段 / 寄存器 / 内存位置：
  - 期望值 / 形态：
- 最小触发步骤：
- 边界：`strict` / `lab-assisted`
- 成功判据：
- 失败判据：
- 若失败，negative 记录：
  - `preconditions`：
  - `reopen_if`：
- 证据落盘：`./wb blob add <file> ...` → `sha256:...`
- 动态实验租约：`./wb lease acquire --owner <worker-id> --exp EXP-<编号>`
- 归因重点：崩溃先看 err / CR2 / retaddr / 本次改了什么
