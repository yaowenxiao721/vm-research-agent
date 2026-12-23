# 实验预注册 EXP-<编号>

> 每个实验只验证一个假设；先写预注册，再跑实验。缺失静态依据或预期可观测量的预注册不合格。

- 关联 intent / 缺口 / 最弱环：
- 推进最弱环的哪一步：`read` / `leak` / `write` / `control` / `chain`（答不上来就不要跑）
- 单一假设（出现 X 即证明 Y）：
- 静态依据：
  - 函数 / 地址 / 反汇编片段：
  - 数据结构偏移 / 字段：
- 预期可观测量：
  - 观测字段 / 寄存器 / 内存位置：
  - 期望值 / 形态：
- 目标状态（`target_state`）：`fresh-boot` / `primed` / `restored` / `unknown`；是否需要/如何恢复 pristine，priming 是否作为严格 payload 的一部分可重放
- 环境保真度：目标 vs 本地沙箱/valgrind 差异、缺失文件/补丁、超时/无效请求估计
- 最小触发步骤：
- 时间盒与进程纪律：预计耗时（本地 fuzz/valgrind 单次 ≤15–20 分钟）、前台 `timeout` 命令、PID 记录 `runs/pids/<EXP-ID>.pid`、禁止 `nohup`/`setsid`/`disown`、结束清理步骤
- 边界：`strict` / `lab-assisted`
- 成功判据：
- 失败判据：
- 若失败，negative 记录：
  - `preconditions`：
  - `reopen_if`：
- 证据落盘：`./wb blob add <file> ...` → `sha256:...`
- 动态实验租约：`./wb lease acquire --owner <worker-id> --exp EXP-<编号>`
- 归因重点：崩溃先看 err / CR2 / retaddr / 本次改了什么
