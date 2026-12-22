# research-agent V2 — 长跑无人值守研究 Agent 框架

哲学：**不限制 Claude，武装 Claude。** Claude Code 原生全工具自主研究；外部只提供三样东西：**单写者长跑 supervisor**、实验环境命令面、外置知识库。

V2.1 控制面已重写：不再有 `quota-watch` / `extend-watch` / Stop 钩子等多个脚本并行猜状态、互相清理标志。所有生命周期决策由 `scripts/supervisor.py` 一个进程持有，状态持久化在文件里，可暂停、可恢复、可审计。

## 快速上手（新任务 clone 后）

```bash
git clone <this-repo> my-task && cd my-task

# 1) 配置模型 API（两个文件；都已 gitignore）
cp .claude/settings.example.json .claude/settings.json   # 填 BASE_URL / AUTH_TOKEN / MODEL
cp lab/api.env.example lab/api.env                       # 填 ANTHROPIC_* 环境变量
cp lab/secrets.env.example lab/secrets.env               # 填实验室凭据（只有 lab/vmlab 会 source）

# 2) 填任务合同与初始状态
$EDITOR TASK.md GAPS.md CHAIN.md primitives/INDEX.md      # 目标/缺口/接口

# 3) 自检
lab/vmlab doctor

# 4) 启动长跑（参数 = 所有程合计的总墙钟预算小时数）
./run.sh 12
./status.sh            # 一屏看进度
scripts/ctl.sh status  # supervisor 状态机快照
```

## 控制面（唯一入口）

```text
./run.sh [hours]                启动 supervisor（前台；进程内管理子 Claude）
scripts/ctl.sh status           查看持久状态（可加 --json）
scripts/ctl.sh pause [reason]   请求暂停：先持久化 PAUSED，再终止当前回合
scripts/ctl.sh resume           从 PAUSED / WAITING_API 恢复
scripts/ctl.sh retry            立即重试 WAITING_API（例如充值后）
scripts/ctl.sh stop [reason]    停止任务（STOPPING -> STOPPED）
scripts/ctl.sh submit [reason]  提交待独立验收（SUBMITTED）
scripts/ctl.sh extend <hours>   延长总预算（由 supervisor 原子更新 deadline）
scripts/ctl.sh trust-reset      人工重置受保护文件哈希（仅 supervisor 未运行时）
scripts/ctl.sh journal [N]      查看最近 N 条 supervisor 事件
```

旧标志仍兼容，但语义已修正：

| 标志 | 含义 | 行为 |
|---|---|---|
| `.stop` | Agent 本程里程碑结束请求 | supervisor 消费并归档；开启**新 leg（新会话）**；缺 HANDOFF 只告警，不阻塞 |
| `.alldone` | 提交待独立验收 | 进入 `SUBMITTED`；**不等于通过验收**，独立 host 观测器仍须按 `TASK.md` / `acceptance/` 判定 |
| `.halt` | 人工停止 | 进入 `STOPPED (human_halt)`；**永不自动删除**；移除后再次 `./run.sh` 才开新 run |

> 不要再用 `pkill -f` / `pgrep -f` 管理长跑进程。supervisor 只停止自己记录的 `(pid, pgid, start_time)` 子进程组。

## 状态机与持久化

```text
RUNNING ──leg_end──────────────→ RUNNING（新 leg / 新会话）
   │
   ├─ pause request ──────────→ PAUSED ──resume──→ RUNNING
   ├─ API failure ────────────→ WAITING_API ──retry/到期──→ RUNNING
   ├─ stop / .halt / deadline
   │  / disk guard ───────────→ STOPPING ──→ STOPPED
   └─ .alldone / submit ──────→ SUBMITTED（独立验收另行执行）
```

- `runs/supervisor/state.json`：原子快照（tmp + fsync + rename）。
- `runs/supervisor/journal.jsonl`：追加事件，每条事件带完整状态快照；状态损坏时可回放恢复。
- `runs/supervisor/run.lock`：单实例锁，防止同一工作区两个 supervisor。
- `runs/supervisor/requests/`：控制请求队列（`ctl.sh` 原子写入，supervisor 消费后归档）。
- `runs/supervisor/consumed/`：被消费的 `.stop` 等标志归档。
- `runs/supervisor/turns/current.{out,err}`：当前回合结构化输出/错误。
- 单写者：只有 supervisor 写状态；外部只读或写请求文件。

## 会话与交接（借鉴 ARTEX 的生命周期模型）

- **新 leg 永远新会话**：`boot.md` + supervisor 状态简报从外部文件重建现场，不继承旧对话。
- **同一 leg 内续跑用 `--resume`**：回合正常结束、单回合超时、进程崩溃、暂停恢复、API 等待恢复，都使用持久化的 `session_id` 续跑。
- **`.stop` 后换程**：supervisor 记录 HANDOFF（最新 `HANDOFF-*.md` ≥200 字节且本 leg 内更新）；缺失/过短仅告警并写入下一程简报，不再用 Stop 钩子卡住停止。
- **长期记忆在外部文件**：`GAPS.md`、`CHAIN.md`、`primitives/`、`ledger.jsonl`、`evidence/blobs/`。自动压缩只是兜底。
- **收尾 settlement**：剩余预算进入 `VMR_SETTLE_SECONDS`（默认 300s）时，下一回合注入 `prompts/settle.md`，要求先写回结论再结束。
- **崩溃恢复**：重启 supervisor 会校验并终止遗留孤儿进程（只按持久身份），然后按持久状态继续；`PAUSED` 不会自动恢复；`SUBMITTED`/`STOPPED` 不会自动重启。

## 长跑保护

- **API 失败**：只根据当前子进程的结构化输出/退出状态分类（quota / auth / network），进入持久 `WAITING_API` 状态并指数退避；不扫描历史日志尾部，不自动改凭据文件，不泄漏 key。
- **总预算**：`deadline_at` 由 supervisor 自己检查（回合执行中也会检查），耗尽进入 `STOPPING`；`extend` 只更新持久 deadline。
- **磁盘保护**：剩余空间低于 `VMR_DISK_MIN_KB`（默认 10,000,000 KB）自动 `STOPPING (disk_guard)`。
- **空转保护**：连续 `VMR_EMPTY_LEG_LIMIT`（默认 3）个 <`VMR_EMPTY_LEG_SECONDS`（默认 300s）且 ledger/GAPS 无变化的 leg → `STOPPED (empty_legs)`。
- **回合超时**：`TURN_TIMEOUT`（默认 5400s）由 supervisor 执行，SIGINT → 宽限 → SIGKILL 进程组，然后同会话续跑。
- **进程归属**：子 Claude 以独立进程组启动；停止/暂停/超时只清理该组，不跨工作区误杀。

## 冒烟测试与离线测试

```bash
# 1) 离线测试：fake Claude CLI 覆盖 happy / missing-handoff / pause-resume /
#    API wait-retry / crash-resume / halt / trust violation+reset / single-instance
#    以及 log.py 时间戳/JSON 校验与 stats.py 无 jq 统计
python3 -m unittest discover -s tests -v

# 2) 真实 CLI 冒烟（不操作虚拟机；验证同会话续跑、.stop 换新会话、HANDOFF、.alldone）
PROMPT_DIR=prompts VMR_PROMPT_SET=smoke ./run.sh 0.2
./status.sh
```

冒烟会在本工作区留下 `runs/smoke/`、`HANDOFF-smoke.md`、`.alldone` 等；真实任务开始前清理这些运行产物。

## 文件地图

| 路径 | 用途 |
|---|---|
| `CLAUDE.md` | 作战手册（纪律/主循环/脱困阶梯/红线），每会话自动加载 |
| `TASK.md` | 冻结合同（目标/授权/验收判据/凭据策略），只能人工改 |
| `GAPS.md` | 攻击缺口图 = 研究方向 |
| `CHAIN.md` | 链台账（主链、最弱环、每程补哪一环） |
| `primitives/` | 原语库，一原语一文件 + `INDEX.md` |
| `ledger.jsonl` | 追加式研究账本；用 `scripts/log.sh` 追加（系统时钟 + 文件锁） |
| `evidence/blobs/` | 内容寻址原始证据（sha256） |
| `HANDOFF-*.md` | 阶段里程碑交接（缺失只告警，不阻塞） |
| `runs/` | 运行时产物；`runs/supervisor/` 是控制面状态 |
| `scripts/supervisor.py` | 唯一生命周期控制面 |
| `scripts/ctl.sh` | 控制客户端 |
| `scripts/log.py`, `scripts/log.sh` | ledger 追加器 + 锁 |
| `scripts/stats.sh`, `scripts/stats.py` | 研究质量指标快照（巡检，无 jq 依赖） |
| `lab/` | `vmlab` 实验命令面 + 凭据模板（实际凭据 gitignored） |
| `acceptance/` | 独立验收协议与 marker 检查器 |
| `prompts/` | 首发/续跑/收尾/冒烟提示词 |
| `status.sh` | 进度聚合快照 |
| `tests/` | supervisor 离线测试与 fake CLI |

## 凭据、完整性与安全

- 凭据只放本地：`lab/api.env`、`lab/secrets.env`、`.claude/settings.json`（均 gitignore）。
- `lab/secrets.env` **不再注入 Claude 子进程环境**；`lab/vmlab` 使用时自行 source。`lab/api.env` 与 settings 的 env 用于模型 CLI。
- 日志与 journal 会脱敏 token/key（`_secret_values` + `sk-*` 形态）；supervisor 不重写 `api.env` / `settings.json`。
- **受保护文件完整性**：第一次运行自动快照 `TASK.md`、`CLAUDE.md`、`acceptance/*`、`run.sh`、`scripts/supervisor.py`、`scripts/ctl.sh`、`scripts/log.*`、`prompts/*.md` 的 sha256 到 `runs/supervisor/trust.json`；启动时和运行中周期性校验，变化则 `STOPPED (trust_violation)`。
  - 合法修改 `TASK.md` 等文件后：停止 supervisor → 人工检查 → `scripts/ctl.sh trust-reset` → 再启动。
  - 同账户下 Agent 仍能写这些文件，这是检测而非强隔离；真正强隔离依赖独立 Host 验收与 V3 安全边界。
- 最终验收只认 `TASK.md` 判据与独立 Host 观测器；`target` 的 stdout/stderr/崩溃/退出码不算成功；`SUBMITTED` 不自动变成通过。

## 停止 / 转向

| 目的 | 命令 |
|---|---|
| 改研究方向 | 直接编辑 `GAPS.md` / `CHAIN.md`（每次续跑都重读） |
| 暂停当前长跑 | `scripts/ctl.sh pause "reason"`；恢复用 `scripts/ctl.sh resume` |
| 人工急停（整个长跑） | `scripts/ctl.sh stop "reason"` 或 `touch .halt` |
| 立即截断当前回合 | `scripts/ctl.sh pause` / `stop`（supervisor 发送 SIGINT→SIGKILL 给子进程组） |
| 确认还活着 | `scripts/ctl.sh status` / `./status.sh` |
| 延长预算 | `scripts/ctl.sh extend <hours>`（需 supervisor 在运行） |

时间语义：`./run.sh 5` 的参数是**所有程加起来的总墙钟预算**；单程没有时间预算，只在写 `HANDOFF-*.md` + `touch .stop`（里程碑）后换程新会话。预算耗尽后再次 `./run.sh <hours>` 会从外部状态开新 run（若 `.halt` 存在则拒绝，需先人工移除）。
